# Estran

> En géographie, l'**estran** est l'interface terrestre délimitée par le point le plus bas et
> le point le plus haut de la marée : la matérialisation sur le rivage de l'influence de la
> Lune, cet astre bienveillant qui agit à distance sur les océans.

**Estran** reprend cette image : une interface locale et autonome entre vous et les modèles
de langage — distants ou locaux — qui travaillent pour vous. Il tourne en continu sur
Windows, Linux, macOS et Raspberry Pi, route chaque tâche vers le modèle adapté à sa
complexité et gère lui-même son contexte, sa mémoire et son travail.

## Ce que fait Estran

- **Accueil conversationnel et vocal :** écrivez ou dictez (Whisper local ou navigateur) vos
  demandes en langage courant ; Estran répond, confie le travail au bon agent ou propose des
  actions sur l'installation, et suit chaque tâche jusqu'au résultat.
- **Multi-modèles, cloud et local :** Anthropic, Google, OpenAI et serveurs compatibles OpenAI
  (Ollama, LM Studio, llama.cpp), avec recommandation de modèles locaux selon votre machine,
  passerelle LiteLLM mutualisée et escalade automatique en cas d'échec.
- **Travail autonome et multi-agents :** kanban par agent et partagé, forum, canaux directs,
  délégations, sous-agents éphémères, files de ressources partagées, tâches planifiées
  (`cron`, `intervalle`, `webhook`, `fichier`, `message`, `github`, `manuel`) et recherche
  proactive en lecture seule.
- **Mémoire, Bible, Compétences et RAG :** mémoire sur 3 étages avec curation, bible de
  projet (décisions et actions tracées), compétences versionnées partageables, et RAG hybride
  à 3 niveaux (vectoriel ONNX/sqlite-vec, hashtags, plein texte flou) sur dossiers, dépôts
  Git, sites web et boîtes IMAP en lecture seule (texte, code, HTML, PDF, Office, OpenDocument).
- **Outils isolés et intégrations :** fichiers, web, exécution dans un bac à sable adapté à
  la plateforme (Podman/Docker, Bubblewrap, Seatbelt macOS, WSL2 ou mode restreint), serveurs
  MCP, et outils Git/GitHub (branches `estran/*` et pull requests).
- **Contrôle et sécurité :** plafonds de budget, politiques d'approbation avec contrôleur
  indépendant, alertes et commandes sur Telegram (e-mail en secours), secrets stockés dans le
  trousseau système, authentification locale par mot de passe et clés d'accès (WebAuthn).
- **Sauvegardes chiffrées et portabilité :** points de sauvegarde Git automatiques sans
  installer Git (avec blocage des secrets), synchronisation chiffrée (AES-SIV) vers un dépôt
  GitHub privé ou un disque/NAS, et migration d'une machine à une autre.
- **Interface accessible et app de bureau :** application web accessible (RGAA/WCAG, thèmes,
  polices basse vision/dyslexie), application de bureau Tauri (barre système, mises à jour
  signées) et observabilité complète (coûts, machine, chronologie, traces, débogage, OTLP).

## Démarrage rapide

Prérequis : [uv](https://docs.astral.sh/uv/) (Python 3.12+ installé automatiquement), et
Node 22 + pnpm 10 si vous compilez l'interface depuis les sources.

> **macOS :** le Python système ou Homebrew ne charge pas les extensions SQLite (`sqlite-vec`).
> Exécutez `export UV_PYTHON_PREFERENCE=only-managed` avant `uv sync`.

```sh
uv sync
cd ui && pnpm install && pnpm build && cd ..
uv run estran superviseur
```

Ouvrez ensuite l'adresse affichée dans le journal (par défaut `http://127.0.0.1:8765/`).

Au premier lancement, l'**assistant de configuration** vous guide pas à pas : apparence,
mot de passe, emplacement des données, détection matérielle, modèles (clé d'API ou modèle
local Ollama), premier agent, Telegram et première source de documents — ou restauration
d'une sauvegarde existante.

Sur une machine sans écran (Raspberry Pi, serveur) :

```sh
uv run estran assistant --reseau   # ouvre l'assistant sur le réseau local avec code à usage unique
```

### Depuis le téléphone

Estran se joint depuis un téléphone par [Tailscale](https://tailscale.com), un réseau privé
entre vos appareils : en HTTPS avec un certificat reconnu, sans rien ouvrir sur Internet, et
avec le mot de passe d'Estran (ou une clé d'accès). La page **Paramètres et technique >
Accès depuis le téléphone** guide pas à pas (connexion de la machine par QR code, publication,
adresse à scanner), puis l'interface s'installe comme une application sur Android et iPhone.
Sans écran : `uv run estran telephone etat` puis `connecter` et `activer`. Voir
[le guide](docs/acces-telephone.md) et l'[ADR 0097](docs/adr/0097-acces-telephone-tailscale-et-application-installable.md).

## Utilisation courante

La quasi-totalité des réglages et actions se font depuis l'interface web. La ligne de commande
(`uv run estran --help`) reste disponible pour l'administration et l'automatisation :

| Besoin | Commande |
| --- | --- |
| Lancer Estran (superviseur + interface) | `uv run estran superviseur` (`--etat` pour vérifier) |
| Installer le démarrage automatique | `uv run estran demarrage installer` (`--simuler` pour prévisualiser, `--mode systeme` sur Pi/VPS) |
| Joindre Estran depuis le téléphone (Tailscale) | `uv run estran telephone etat` · `connecter` · `activer` · `retirer` |
| Déplacer le dossier de données | `uv run estran donnees emplacement --deplacer /chemin/estran` |
| Créer ou restaurer un point de sauvegarde | `uv run estran sauvegarde creer --nom "avant essai"` · `estran sauvegarde restaurer <point>` |
| Relier et synchroniser un dépôt distant | `uv run estran depot relier <url-ou-dossier>` · `estran depot synchroniser` |
| Migrer vers une nouvelle machine | `uv run estran migration cloner <source>` · `analyser` · `importer` · `exporter` |
| Consulter les journaux ou passer en DEBUG | `uv run estran journaux afficher --niveau WARN` · `estran journaux niveau estran.api DEBUG` |
| Vérifier ou tester un modèle | `uv run estran modeles lister` · `estran modeles tester <nom>` |

### Confier du travail depuis un programme (API à jeton)

Un programme à vous (script, domotique, autre machine) peut créer des cartes pour un agent :
créez un jeton dans **Configuration › Jetons d'API** (un programme, un agent, un projet ; le
jeton n'est affiché qu'une fois). La carte suit le chemin habituel (budgets, règles
d'approbation) et les décisions restent les vôtres : le programme suit l'état, lit le livrable
et peut annuler sa carte, rien d'autre.

```sh
curl -H "Authorization: Bearer $JETON" -H "Content-Type: application/json" \
     -d '{"demande": "Résume les nouveautés du dépôt"}' http://127.0.0.1:8765/api/client/cartes
curl -H "Authorization: Bearer $JETON" http://127.0.0.1:8765/api/client/cartes/<id>
```

Depuis une autre machine, passez par un mandataire TLS (Tailscale Serve, Caddy) ou un tunnel
SSH : l'API n'écoute que sur la boucle locale. Détails :
[ADR 0096](docs/adr/0096-api-a-jeton-pour-les-programmes-clients.md).

## Configuration et secrets

- Les fichiers de `config/` sont éditables depuis **Configuration** dans l'interface web et
  relus à chaud par le superviseur (`modeles`, `roles`, `routage`, `agents`, `budgets`,
  `politique`, `outils`, `planification`, `proactif`, `alertes`, `sources`), sauf `estran.yaml`
  qui demande un redémarrage.
- Les secrets (clés d'API, jetons Telegram/GitHub, clé de chiffrement) ne figurent jamais dans
  la configuration : ils vivent dans le trousseau du système (ou `<données>/coffre.json` sur
  une machine sans trousseau), et peuvent être surchargés par variables d'environnement.
- Toute clé de `estran.yaml` peut être surchargée via `ESTRAN_<CHEMIN>` avec double souligné
  (ex. `ESTRAN_API__PORT=8800`).

## Développement

```sh
uv run pytest         # tests unitaires, conformité des contrats, architecture
uv run ruff check .   # lint
uv run ruff format .  # formatage
uv run mypy           # typage strict
```

Pour l'interface web (`pnpm dev`, `pnpm typecheck`, tests E2E Playwright et axe-core), voir
[ui/README.md](ui/README.md).

### Organisation du dépôt

```text
src/estran/
  core/          noyau : boucle, ordonnanceur, routage, compaction, politique, planification
  interfaces/    contrats versionnés des modules (protocoles) et types partagés
  modules/       implémentations par défaut (modèles, RAG, outils, bac à sable, canaux, bus…)
  persistance/   bases SQLite (WAL), migrations Alembic, magasin d'objets, sauvegardes Git/LFS
  api/           API locale HTTP + SSE et service de l'interface web
  cli*.py        ligne de commande « estran »
config/          configuration par défaut et schémas JSON
ui/              interface web React / TypeScript / React Aria
desktop/         application de bureau Tauri et installateurs
evals/           jeux d'évaluation (compaction, tâches de référence)
tests/           tests unitaires, intégration, conformité et architecture
docs/            plan de développement, décisions d'architecture (ADR), accessibilité RGAA
```

Le noyau (`estran.core`) ne dépend que de `estran.interfaces` : les modules et plugins se
déclarent par points d'entrée Python dans le groupe `estran.modules` avec leur version de
contrat.

## Documentation et contribution

- [Plan de développement](docs/plan-developpement.md)
- [Décisions d'architecture (ADR)](docs/adr/)
- [Interface web](ui/README.md)

Le code, les commentaires et la documentation sont rédigés en français (identifiants techniques
sans accents). Une branche et une pull request par évolution, avec tests verts et références
aux exigences (`EF-*`, `ET-*`) le cas échéant.

## Licence

Estran est distribué sous [licence Apache 2.0](LICENSE).
