; Crochets de l'installateur NSIS d'Estran (EF-INS-08, ET-ACC-06 ; ADR 0045).
;
; L'installateur reste minimal : toute la configuration se fait ensuite dans l'assistant web
; accessible. À la désinstallation, les données (dossier %LOCALAPPDATA%\Estran) sont toujours
; conservées ; on propose de les exporter d'abord dans une archive sur le Bureau.
;
; Pas de question si :
; - la désinstallation est silencieuse (/S) ou fait partie d'une mise à jour (/UPDATE) ;
; - l'application l'a lancée après avoir déjà traité les données (/DONNEES_TRAITEES).

!macro NSIS_HOOK_PREUNINSTALL
  IfSilent estran_donnees_fin
  ClearErrors
  ${GetOptions} $CMDLINE "/DONNEES_TRAITEES" $R1
  IfErrors 0 estran_donnees_fin
  ClearErrors
  ${GetOptions} $CMDLINE "/UPDATE" $R1
  IfErrors 0 estran_donnees_fin

  MessageBox MB_YESNOCANCEL|MB_ICONQUESTION|MB_DEFBUTTON2 \
    "Vos données Estran (agents, mémoire, points de sauvegarde) restent sur cet ordinateur après la désinstallation.$\r$\n$\r$\nVoulez-vous aussi les exporter dans une archive sur le Bureau ?$\r$\n$\r$\nOui : exporter, puis désinstaller.$\r$\nNon : désinstaller sans exporter (les données restent ici).$\r$\nAnnuler : ne rien désinstaller." \
    /SD IDNO IDYES estran_donnees_exporter IDNO estran_donnees_fin
  Abort

  estran_donnees_exporter:
    DetailPrint "Export des données Estran sur le Bureau…"
    nsExec::ExecToLog '"$INSTDIR\coeur\estran-coeur.exe" bureau exporter --dossier "$DESKTOP"'
    Pop $R2
    StrCmp $R2 "0" estran_donnees_fin
    MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION \
      "L'export des données a échoué (code $R2). Les données restent sur cet ordinateur.$\r$\n$\r$\nOK : désinstaller quand même.$\r$\nAnnuler : ne rien désinstaller." \
      /SD IDOK IDOK estran_donnees_fin
    Abort

  estran_donnees_fin:
!macroend
