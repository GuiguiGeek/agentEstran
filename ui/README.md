# Interface web

Application monopage en TypeScript, React 19 et composants React Aria, servie par l'API locale
(ET-UI-01, [ADR 0015](../docs/adr/0015-interface-minimale.md)). La même application sera
affichée par la fenêtre Tauri (lot 5) et par un navigateur.

Écrans : **Agents** (état du superviseur et des agents, suspension, reprise, message),
**Kanban** (colonnes par état, création et déplacement de cartes au clavier), **Journal**
(derniers événements, filtres, actualisation en direct) et **Apparence** (thème, police de
lisibilité, taille du texte, contraste, animations).

## Utiliser

```sh
cd ui
pnpm install      # Node 22 et pnpm 10 ; aucun script d'installation n'est exécuté
pnpm build        # construit dans src/estran/api/statique
cd ..
uv run estran superviseur        # sert l'interface, adresse affichée dans le journal
# ou, sans superviseur (lecture seule, sans commandes aux agents) :
uv run estran interface --ouvrir
```

L'adresse par défaut est <http://127.0.0.1:8765/> ; si le port est pris, un autre est choisi
et noté dans `<dossier de données>/interface.json`. L'API n'écoute que sur la machine
elle-même tant que l'authentification n'existe pas (ET-SEC-06). Sa documentation est sur
`/api/docs`.

## Développer

```sh
uv run estran interface          # API sur 8765
cd ui && pnpm dev                # Vite relaie /api et /polices vers l'API
```

Règles :

- composants interactifs React Aria uniquement (ET-ACC-01), éléments HTML sémantiques pour le
  reste (titres, listes, tableaux avec légende) ;
- aucune couleur, police, taille ou durée en dur : seulement les propriétés `--estran-*` des
  jetons de thème (ET-THM-02) ;
- pas de glisser-déposer sans équivalent au clavier ; messages en direct via la région
  `aria-live` commune (`useDirect().annoncer`), qui regroupe les annonces (ET-ACC-05) ;
- `?theme=<id>`, `?police=dyslexie` ou `?schema=sombre` dans l'adresse prévisualisent un
  réglage sans l'enregistrer.

## Tester

```sh
pnpm typecheck
pnpm build && pnpm test:e2e
```

Les tests Playwright lancent un serveur de démonstration (`e2e/serveur_demo.py`, données
jetables et superviseur simulé), puis passent axe-core (WCAG 2.2 A et AA) sur chaque écran
et chaque thème livré, et des parcours au clavier seul (ET-ACC-02). Avec un Chromium déjà
installé : `ESTRAN_CHROMIUM=/chemin/vers/chrome pnpm test:e2e` ; sinon
`pnpm exec playwright install chromium` une fois.
