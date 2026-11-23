; Tauri NSIS hooks.
;
; The shortcuts created by the installer point at irecon-desktop.exe and thus
; inherit its embedded icon. Windows may keep showing the old icon from the
; Explorer icon cache after an upgrade, so refresh the cache once installation
; has finished.

!macro NSIS_HOOK_PREINSTALL
!macroend

!macro NSIS_HOOK_POSTINSTALL
  DetailPrint "Refreshing Explorer icon cache..."
  nsExec::ExecToLog '"$SYSDIR\ie4uinit.exe" -show'
  Pop $0
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
!macroend

!macro NSIS_HOOK_PREUNINSTALL
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
!macroend
