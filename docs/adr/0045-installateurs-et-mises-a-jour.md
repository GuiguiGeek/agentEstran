# ADR 0045 : installateurs natifs, signatures, mises à jour et désinstallation

- Statut : proposée
- Date : 2026-12-09

## Contexte

Estran DOIT être livré en installateurs natifs signés (EF-INS-01), construits seulement par
l'intégration continue, signés et accompagnés de leurs empreintes (ET-QUA-05). Les mises à
jour DOIVENT être proposées et appliquées depuis l'interface, avec sauvegarde préalable et
retour arrière possible (EF-INS-07, ET-PLT-05) ; la désinstallation DOIT proposer de conserver
ou d'exporter les données (EF-INS-08) ; l'installateur reste minimal (ET-ACC-06). Règle du
projet : aucun surcoût. Un certificat Authenticode et un compte Apple Developer sont payants.

## Décision

1. **Workflow manuel « Installateurs »** (`.github/workflows/installateurs.yml`), une machine
   native par cible : `linux-x64` (Ubuntu 22.04 pour la compatibilité glibc : AppImage, .deb,
   .rpm), `linux-arm64` (.deb pour Raspberry Pi OS 64 bits), `windows-x64` (NSIS, installation
   par utilisateur, sans droits d'administrateur), `macos-arm64` et `macos-x64` (DMG et
   archive de mise à jour). Deux DMG plutôt qu'un universel : le cœur gelé ne peut pas être
   universel (roues natives par architecture). Option « publier » : version brouillon dans
   Releases avec `latest.json` et `SHA256SUMS`, à relire puis publier à la main.
2. **Signatures sans coût** : une clé minisign (`pnpm tauri signer generate`) signe chaque
   livrable (`.sig`), et le module de mise à jour de Tauri refuse tout paquet dont la
   signature ne correspond pas à la clé publique embarquée. Clé privée dans le secret
   `TAURI_SIGNING_PRIVATE_KEY` (et son mot de passe), clé publique dans la variable
   `TAURI_UPDATER_PUBKEY`. Sans elles, les installateurs sont construits sans mise à jour
   automatique et l'application le dit. macOS : signature ad hoc sans notarisation ;
   Windows : pas de signature Authenticode. Écart assumé à EF-INS-01, à lever si le projet
   obtient un certificat (SignPath gratuit pour les projets publics, compte Apple).
3. **Version** : celle de `pyproject.toml`, convertie en semver pour Tauri
   (`0.1.0.dev0` → `0.1.0-dev.0`, `desktop/outils/publication.py`).
4. **Mise à jour depuis l'interface** (page locale « Mises à jour », menu de la barre) :
   recherche, notes de version, puis « Installer et redémarrer » : point de sauvegarde
   `mise_a_jour` créé par le cœur (`POST /api/bureau/sauvegarde` ; pas de point, pas
   d'installation), inscrit dans `<dossier>/bureau-maj.json`, arrêt propre du cœur,
   téléchargement, vérification de la signature, installation, redémarrage.
5. **Retour arrière** : « Revenir à la version précédente » réinstalle la version d'avant
   depuis sa propre publication (`releases/download/v<version>/latest.json`, signature
   vérifiée de même). À son premier lancement, cette version restaure les données du point pris
   avant la mise à jour (`estran sauvegarde restaurer <point> --oui --avec-config`, qui
   sauvegarde l'état courant avant) puis lance le cœur. Les actions externes faites entre-temps
   ne sont pas annulées ; la page le dit avant confirmation.
6. **Désinstallation** : les données sont toujours conservées. Page locale « Désinstaller
   Estran » (toutes plateformes) : conserver, ou exporter dans une archive
   (`estran bureau exporter` : l'archive de `estran migration exporter`, ADR 0042,
   réimportable sur une autre machine ; à défaut un zip de la racine sans fichiers de
   processus), puis lancement de la désinstallation
   du système (programme NSIS, corbeille du Finder, `pkexec dpkg --remove` ou `rpm -e`,
   suppression de l'AppImage ; commande à copier en cas d'échec). Le programme de
   désinstallation NSIS pose aussi la question (export sur le Bureau) quand on le lance depuis
   Windows, sauf en mode silencieux ou en mise à jour.

## Conséquences

- Sur un dépôt privé, les publications ne sont pas téléchargeables sans authentification :
  les mises à jour automatiques ne fonctionneront qu'une fois le dépôt (ou un dépôt de
  publications) public. Le dépôt des publications est réglable à la construction
  (`DEPOT_MAJ_ESTRAN`).
- Premier lancement sur macOS : clic droit puis « Ouvrir » (application non notarisée).
  Sous Windows, SmartScreen avertit jusqu'à ce que l'installateur ait une réputation.
- Le paquet .deb ou .rpm ne pose aucune question à la désinstallation (gestionnaires non
  interactifs) ; les données dans le dossier personnel ne sont de toute façon jamais
  touchées par le gestionnaire de paquets.
- Une mise à jour .deb ou .rpm demande le mot de passe administrateur (pkexec).
