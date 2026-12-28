const { app, BrowserWindow, ipcMain, clipboard, nativeImage, shell, dialog, Menu } = require('electron');
const { spawn } = require('child_process');
const http = require('http');
const path = require('path');
const fs = require('fs');

let autoUpdater = null;
try {
  ({ autoUpdater } = require('electron-updater'));
} catch (_eUpdater) {
  autoUpdater = null;
}

const IPC_COPY_IMAGE = 'estudio-ia:copy-image-data-url';
const IPC_GET_APP_INFO = 'estudio-ia:get-app-info';
const UPDATE_CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;

let mainWindow = null;
let splashWindow = null;
let backendProc = null;
let isQuitting = false;
let updateCheckTimer = null;
let updatePromptShownForVersion = '';

function registerIpcHandlers() {
  ipcMain.handle(IPC_COPY_IMAGE, async (_event, dataUrl) => {
    try {
      if (typeof dataUrl !== 'string' || !/^data:image\/(png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=\s]{16,}$/i.test(dataUrl.trim())) {
        return { ok: false, error: 'Invalid image data URL' };
      }
      const img = nativeImage.createFromDataURL(dataUrl.trim());
      if (!img || (typeof img.isEmpty === 'function' && img.isEmpty())) {
        return { ok: false, error: 'Empty or unreadable image payload' };
      }
      clipboard.writeImage(img);
      return { ok: true };
    } catch (err) {
      return { ok: false, error: String((err && err.message) || err || 'Clipboard write failed') };
    }
  });

  ipcMain.handle(IPC_GET_APP_INFO, async () => {
    return {
      version: typeof app.getVersion === 'function' ? app.getVersion() : '1.0.0',
      dataDir: typeof app.getPath === 'function' ? app.getPath('userData') : '',
    };
  });
}

function resolveBackendCommand() {
  const dataDir = app.getPath('userData');
  if (app.isPackaged) {
    const exeName = process.platform === 'win32' ? 'estudio_ia_backend.exe' : 'estudio_ia_backend';
    const bundledExe = path.join(process.resourcesPath, 'backend', exeName);
    if (fs.existsSync(bundledExe)) {
      return {
        command: bundledExe,
        args: ['--host', '127.0.0.1', '--port', '0', '--data-dir', dataDir],
        cwd: path.dirname(bundledExe),
      };
    }
  }
  const repoRoot = path.resolve(__dirname, '..');
  const scriptPath = path.join(repoRoot, 'run_desktop_backend.py');
  const pyCmd = process.env.ESTUDIO_IA_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  return {
    command: pyCmd,
    args: [scriptPath, '--host', '127.0.0.1', '--port', '0', '--data-dir', dataDir],
    cwd: repoRoot,
  };
}

function checkHealthOnce(baseUrl) {
  return new Promise((resolve) => {
    try {
      const req = http.get(`${baseUrl.replace(/\/+$/, '')}/_stcore/health`, (res) => {
        res.resume();
        resolve(res.statusCode === 200);
      });
      req.on('error', () => resolve(false));
      req.setTimeout(1500, () => {
        req.destroy();
        resolve(false);
      });
    } catch (_e) {
      resolve(false);
    }
  });
}

function spawnBackendAndWait(timeoutMs = 35000) {
  return new Promise((resolve, reject) => {
    const spec = resolveBackendCommand();
    const child = spawn(spec.command, spec.args, {
      cwd: spec.cwd,
      env: { ...process.env, PYTHONUNBUFFERED: '1' },
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });
    backendProc = child;

    let settled = false;
    let stdoutBuf = '';
    let stderrTail = '';

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      reject(new Error(`Timeout iniciando backend local (${timeoutMs} ms). ${stderrTail.slice(-400)}`));
    }, timeoutMs);

    function finishOk(url) {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(url);
    }

    function finishErr(err) {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(err);
    }

    child.stdout.on('data', async (chunk) => {
      stdoutBuf += chunk.toString('utf8');
      const lines = stdoutBuf.split(/\r?\n/);
      stdoutBuf = lines.pop() || '';
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith('{') || !line.endsWith('}')) continue;
        try {
          const evt = JSON.parse(line);
          if (evt && evt.event === 'listening' && evt.url) {
            let ok = false;
            for (let attempt = 0; attempt < 5; attempt++) {
              ok = await checkHealthOnce(evt.url);
              if (ok) break;
              await new Promise((r) => setTimeout(r, 400));
            }
            if (ok) {
              finishOk(evt.url);
            } else {
              const msg = `El backend local respondió en ${evt.url}, pero falló la verificación /_stcore/health tras 5 intentos.`;
              console.error('[EstudioIA]', msg);
              finishErr(new Error(msg));
            }
          } else if (evt && evt.event === 'error') {
            finishErr(new Error(evt.error || 'Error iniciando backend local'));
          }
        } catch (_e) {}
      }
    });

    child.stderr.on('data', (chunk) => {
      stderrTail += chunk.toString('utf8');
      if (stderrTail.length > 4000) stderrTail = stderrTail.slice(-4000);
    });

    child.on('error', (err) => finishErr(err));
    child.on('exit', (code) => {
      if (!settled) {
        finishErr(new Error(`Backend local terminó inesperadamente (código ${code}). ${stderrTail.slice(-400)}`));
      }
    });
  });
}

function stopBackend() {
  if (!backendProc) return;
  const proc = backendProc;
  const pid = proc.pid;
  backendProc = null;
  if (process.platform === 'win32' && pid) {
    try {
      spawn('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
      return;
    } catch (_e) {}
  }
  if (proc.killed) return;
  try {
    proc.kill('SIGTERM');
  } catch (_e) {
    try { proc.kill(); } catch (_e2) {}
  }
}

function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 440,
    height: 300,
    frame: false,
    resizable: false,
    center: true,
    backgroundColor: '#020617',
    show: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  splashWindow.loadFile(path.join(__dirname, 'splash.html'));
}

function createMainWindow(targetUrl) {
  mainWindow = new BrowserWindow({
    width: 1120,
    height: 760,
    minWidth: 360,
    minHeight: 420,
    resizable: true,
    title: 'Estudio IA — Prompts + Alta de Odoo',
    backgroundColor: '#0B1120',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  if (Menu && typeof Menu.setApplicationMenu === 'function') {
    Menu.setApplicationMenu(null);
  }

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  // Evita que soltar una foto ligeramente fuera de un dropzone navegue la ventana a file://
  const allowedOrigin = (() => {
    try {
      return new URL(targetUrl).origin;
    } catch (_e) {
      return '';
    }
  })();
  mainWindow.webContents.on('will-navigate', (event, navUrl) => {
    try {
      const parsed = new URL(navUrl);
      if (allowedOrigin && parsed.origin === allowedOrigin) {
        return;
      }
      event.preventDefault();
      if (/^https?:$/i.test(parsed.protocol)) {
        shell.openExternal(navUrl);
      }
    } catch (_e) {
      event.preventDefault();
    }
  });

  function triggerDesktopBack() {
    if (!mainWindow || mainWindow.isDestroyed() || !mainWindow.webContents) return;
    const js = '(function(){try{return typeof window.__buenaHandleNativeBack==="function"?String(window.__buenaHandleNativeBack("desktop_back")||""):"";}catch(e){return "";}})()';
    mainWindow.webContents.executeJavaScript(js, true).then((res) => {
      if (res === 'handled' || res === 'armed' || res === 'blocked' || res === 'root') return;
      if (mainWindow && !mainWindow.isDestroyed() && mainWindow.webContents && mainWindow.webContents.canGoBack()) {
        mainWindow.webContents.goBack();
      }
    }).catch(() => {
      if (mainWindow && !mainWindow.isDestroyed() && mainWindow.webContents && mainWindow.webContents.canGoBack()) {
        mainWindow.webContents.goBack();
      }
    });
  }

  mainWindow.on('app-command', (_ev, cmd) => {
    if (cmd === 'browser-backward') {
      triggerDesktopBack();
    } else if (cmd === 'browser-forward' && mainWindow && !mainWindow.isDestroyed() && mainWindow.webContents.canGoForward()) {
      mainWindow.webContents.goForward();
    }
  });

  mainWindow.on('swipe', (_ev, direction) => {
    if (direction === 'left') {
      triggerDesktopBack();
    } else if (direction === 'right' && mainWindow && !mainWindow.isDestroyed() && mainWindow.webContents.canGoForward()) {
      mainWindow.webContents.goForward();
    }
  });

  mainWindow.webContents.on('before-input-event', (event, input) => {
    if (!input || input.type !== 'keyDown') return;
    const isMac = process.platform === 'darwin';
    const isBackShortcut =
      input.key === 'BrowserBack' ||
      input.key === 'GoBack' ||
      (!isMac && input.alt && !input.control && !input.meta && input.key === 'ArrowLeft') ||
      (isMac && input.meta && !input.control && !input.alt && input.key === '[');
    if (isBackShortcut) {
      event.preventDefault();
      triggerDesktopBack();
    }
  });

  mainWindow.once('ready-to-show', () => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.show();
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  let loadRetries = 0;
  mainWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (!isMainFrame || errorCode === -3) return;
    console.error(`[EstudioIA] did-fail-load (${errorCode}): ${errorDescription} (${validatedURL})`);
    if (loadRetries < 3 && mainWindow && !mainWindow.isDestroyed()) {
      loadRetries += 1;
      setTimeout(() => {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.loadURL(targetUrl);
        }
      }, 600);
    }
  });

  mainWindow.loadURL(targetUrl);
}

const UPDATE_CHECK_INTERVAL_MS_FAST = 30 * 60 * 1000;

function setupDesktopAutoUpdater() {
  if (!autoUpdater || !app.isPackaged) return;
  if (process.platform !== 'win32') return;
  if (process.env.PORTABLE_EXECUTABLE_DIR) return;

  try {
    autoUpdater.autoDownload = true;
    autoUpdater.autoInstallOnAppQuit = true;
    autoUpdater.allowDowngrade = false;
  } catch (_eCfg) {
    return;
  }

  let installingUpdate = false;
  const installAndRestartNow = () => {
    if (installingUpdate) return;
    installingUpdate = true;
    isQuitting = true;
    stopBackend();
    try {
      autoUpdater.quitAndInstall(false, true);
    } catch (_eQuit) {
      installingUpdate = false;
    }
  };

  autoUpdater.on('error', () => {});
  autoUpdater.on('update-downloaded', (info) => {
    const ver = String((info && info.version) || '').trim();
    if (ver && updatePromptShownForVersion === ver) return;
    updatePromptShownForVersion = ver || 'downloaded';
    const parentWin = (mainWindow && !mainWindow.isDestroyed()) ? mainWindow : undefined;
    // Actualización obligatoria: se instala y reinicia automáticamente al cerrar el aviso
    const autoRestartTimer = setTimeout(installAndRestartNow, 15000);
    if (autoRestartTimer && typeof autoRestartTimer.unref === 'function') autoRestartTimer.unref();
    dialog.showMessageBox(parentWin, {
      type: 'info',
      title: 'Estudio IA — Actualización obligatoria',
      message: ver ? `Actualizando automáticamente a la versión ${ver}` : 'Actualizando automáticamente',
      detail: 'Se descargó la corrección más reciente. El programa se reiniciará ahora para aplicar los cambios.',
      buttons: ['Actualizar y reiniciar ahora'],
      defaultId: 0,
      cancelId: 0,
      noLink: true,
    }).then(() => {
      clearTimeout(autoRestartTimer);
      installAndRestartNow();
    }).catch(() => {
      clearTimeout(autoRestartTimer);
      installAndRestartNow();
    });
  });

  const runCheck = () => {
    try {
      autoUpdater.checkForUpdates().catch(() => {});
    } catch (_eChk) {}
  };

  const initialTimer = setTimeout(runCheck, 1500);
  if (initialTimer && typeof initialTimer.unref === 'function') initialTimer.unref();
  updateCheckTimer = setInterval(runCheck, UPDATE_CHECK_INTERVAL_MS_FAST);
  if (updateCheckTimer && typeof updateCheckTimer.unref === 'function') updateCheckTimer.unref();
}

registerIpcHandlers();

const gotLock = typeof app.requestSingleInstanceLock === 'function' ? app.requestSingleInstanceLock() : true;
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    createSplashWindow();
    try {
      const url = await spawnBackendAndWait(35000);
      createMainWindow(url);
      setupDesktopAutoUpdater();
    } catch (err) {
      if (splashWindow && !splashWindow.isDestroyed()) {
        splashWindow.close();
        splashWindow = null;
      }
      dialog.showErrorBox(
        'Estudio IA — Error de inicio',
        `No se pudo iniciar el servidor local de Estudio IA:\n\n${String((err && err.message) || err)}`
      );
      stopBackend();
      app.quit();
    }
  });

  app.on('before-quit', () => {
    isQuitting = true;
    if (updateCheckTimer) {
      clearInterval(updateCheckTimer);
      updateCheckTimer = null;
    }
    stopBackend();
  });

  app.on('window-all-closed', () => {
    stopBackend();
    if (process.platform !== 'darwin' || isQuitting) {
      app.quit();
    }
  });
}
