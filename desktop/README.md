# Application de bureau et installateurs

Application Tauri 2 qui lance le cœur Python gelé comme processus compagnon, l'affiche dans une
fenêtre native et le suit depuis la barre système (EF-GUI-01, ET-PLT-02 ;
[ADR 0044](../docs/adr/0044-application-de-bureau.md)). Les installateurs natifs sont construits
par le workflow manuel « Installateurs » ([ADR 0045](../docs/adr/0045-installateurs-et-mises-a-jour.md)).

| Dossier | Contenu |
| --- | --- |
| `coeur/` | Point d'entrée et recette PyInstaller du cœur gelé (`estran-coeur`) |
| `src-tauri/` | Application Rust : surveillance du cœur, barre système, mises à jour, désinstallation |
| `src-tauri/windows/hooks.nsh` | Question « exporter vos données ? » du programme de désinstallation Windows |
| `interface/` | Pages livrées avec l'application : chargement, mises à jour, désinstallation |
| `e2e/` | Tests Playwright et axe-core de ces pages (API de Tauri simulée) |
| `outils/publication.py` | Version semver, collecte des livrables, `latest.json`, `SHA256SUMS` |
| `icones/` | Logo source (SVG) ; `src-tauri/icons/` en est généré par `pnpm tauri icon` |

## Construire en local

Depuis la racine du dépôt (Linux : `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev
librsvg2-dev libxdo-dev` d'abord) :

```sh
(cd ui && pnpm install && pnpm build)                       # interface web, embarquée
uv run --with pyinstaller==6.22.3 pyinstaller --noconfirm desktop/coeur/estran-coeur.spec
mkdir -p desktop/src-tauri/coeur && cp -R dist/estran-coeur desktop/src-tauri/coeur/
cd desktop && pnpm install && pnpm tauri build --bundles deb  # ou appimage, nsis, dmg…
```

En développement, `CHEMIN_COEUR_ESTRAN=/chemin/vers/estran-coeur cargo run` (dans `src-tauri/`)
utilise un autre exécutable du cœur. Les variables `ESTRAN_*` sont réservées aux surcharges de
`estran.yaml`.

Tests : `cargo clippy --all-targets && cargo test` dans `src-tauri/`, `pnpm test:e2e` ici.

## Installateurs et signatures (sans coût)

Lancer *Actions > Installateurs > Run workflow* et choisir une cible, ou toutes. Pour des mises
à jour signées, une seule fois :

1. `cd desktop && pnpm tauri signer generate -w ~/.tauri/estran.key` (choisir un mot de passe,
   garder la clé privée en lieu sûr : sans elle, les installations existantes ne pourront plus
   être mises à jour) ;
2. dans *Settings > Environments*, environnement `publication` (branche `main` seulement,
   relecteur requis) : secrets `TAURI_SIGNING_PRIVATE_KEY` (contenu de `estran.key`) et
   `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` ; dans *Settings > Secrets and variables > Actions*,
   variable `TAURI_UPDATER_PUBKEY` (contenu de `estran.key.pub`).

Sans certificat payant : macOS ouvre l'application après un clic droit puis « Ouvrir »
(signature ad hoc, pas de notarisation) ; Windows SmartScreen avertit au premier lancement.
Les mises à jour automatiques lisent les publications du dépôt : elles ne fonctionnent que si
ces publications sont téléchargeables sans compte (dépôt public).

L'installateur natif reste minimal ; toute la configuration passe par l'assistant web
accessible (ET-ACC-06).
