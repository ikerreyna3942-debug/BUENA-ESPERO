const { contextBridge, ipcRenderer } = require('electron');

const IPC_COPY_IMAGE = 'estudio-ia:copy-image-data-url';
const IPC_GET_APP_INFO = 'estudio-ia:get-app-info';

const VALID_IMAGE_DATA_URL_RE = /^data:image\/(png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=\s]{16,}$/i;

contextBridge.exposeInMainWorld('estudioIADesktop', {
  isDesktop: true,
  async copyImageDataUrl(dataUrl) {
    if (typeof dataUrl !== 'string' || !VALID_IMAGE_DATA_URL_RE.test(dataUrl.trim())) {
      return { ok: false, error: 'Invalid image data URL' };
    }
    try {
      const res = await ipcRenderer.invoke(IPC_COPY_IMAGE, dataUrl.trim());
      if (res && typeof res === 'object') {
        return res;
      }
      return { ok: Boolean(res) };
    } catch (err) {
      return { ok: false, error: String((err && err.message) || err || 'IPC copy failed') };
    }
  },
  async getAppInfo() {
    try {
      const info = await ipcRenderer.invoke(IPC_GET_APP_INFO);
      if (info && typeof info === 'object') {
        return {
          version: String(info.version || '1.0.0'),
          dataDir: String(info.dataDir || ''),
        };
      }
    } catch (_e) {}
    return { version: '1.0.0', dataDir: '' };
  },
});
