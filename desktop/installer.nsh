!macro customInit
  Push $0
  nsExec::Exec 'taskkill /F /IM "estudio_ia_backend.exe" /T'
  Pop $0
  Pop $0
!macroend
