; Crochets de l'installateur NSIS d'Estran (EF-INS-08, ET-ACC-06 ; ADR 0045).
;
; L'installateur reste minimal : toute la configuration se fait ensuite dans l'assistant web
; accessible. Seule question à l'installation (ADR 0077) : où ranger les données, quand le
; dossier par défaut %LOCALAPPDATA%\Estran est sur un disque système qui manque de place. Le
; choix est écrit dans %LOCALAPPDATA%\Estran\emplacement.txt (une ligne, le chemin), que le
; cœur lit ensuite ; il se change plus tard dans « Paramètres et technique > Emplacement des
; données ». À la désinstallation, les données sont toujours conservées ; on propose de les
; exporter d'abord dans une archive sur le Bureau.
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

; Emplacement des données (ADR 0077). Pas de question si l'installation est silencieuse, si
; c'est une mise à jour, ou si des données ou un emplacement existent déjà (réinstallation).
!macro NSIS_HOOK_POSTINSTALL
  IfSilent estran_emplacement_fin
  ClearErrors
  ${GetOptions} $CMDLINE "/UPDATE" $R1
  IfErrors 0 estran_emplacement_fin
  IfFileExists "$LOCALAPPDATA\Estran\config\*.*" estran_emplacement_fin
  IfFileExists "$LOCALAPPDATA\Estran\emplacement.txt" estran_emplacement_fin

  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 \
    "Estran range ses données (configuration, mémoire des agents, sauvegardes, journaux) dans :$\r$\n$LOCALAPPDATA\Estran$\r$\n$\r$\nElles grossissent avec le temps. Voulez-vous choisir un autre emplacement, par exemple sur un autre disque ?$\r$\n$\r$\nVous pourrez aussi le changer plus tard dans Paramètres et technique > Emplacement des données." \
    /SD IDNO IDNO estran_emplacement_fin

  nsDialogs::SelectFolderDialog "Dossier où Estran rangera ses données (un sous-dossier Estran y sera créé)" ""
  Pop $R2
  StrCmp $R2 "error" estran_emplacement_fin
  StrCmp $R2 "" estran_emplacement_fin
  ; « D:\ » donne « D:\Estran » ; un dossier déjà nommé Estran est gardé tel quel.
  StrCpy $R3 $R2 1 -1
  StrCmp $R3 "\" 0 +2
    StrCpy $R2 $R2 -1
  StrCpy $R3 $R2 7 -7
  StrCmp $R3 "\Estran" +2 0
    StrCpy $R2 "$R2\Estran"
  ClearErrors
  CreateDirectory "$R2"
  IfErrors estran_emplacement_erreur
  CreateDirectory "$LOCALAPPDATA\Estran"
  FileOpen $R4 "$LOCALAPPDATA\Estran\emplacement.txt" w
  IfErrors estran_emplacement_erreur
  FileWriteUTF16LE /BOM $R4 "$R2$\r$\n"
  FileClose $R4
  DetailPrint "Données d'Estran : $R2"
  Goto estran_emplacement_fin

  estran_emplacement_erreur:
    MessageBox MB_OK|MB_ICONEXCLAMATION \
      "Impossible d'utiliser $R2. Estran gardera ses données dans $LOCALAPPDATA\Estran ; vous pourrez les déplacer depuis Paramètres et technique > Emplacement des données." \
      /SD IDOK

  estran_emplacement_fin:
!macroend
