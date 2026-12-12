# Estran

Estran est un agent harnais autonome : il tourne en continu, choisit pour chaque tâche le
modèle de langage adapté à sa complexité et gère lui-même son contexte, sa mémoire et son
travail. Il fonctionne sous Windows, Linux, macOS et Raspberry Pi.

> **État : squelette.** Les contrats des modules, la configuration et l'outillage sont en
> place ; les modules eux-mêmes arrivent lot par lot (voir le
> [plan de développement](docs/plan-developpement.md)).

## Références

- [Spécifications fonctionnelles](https://claude.ai/artifact/XgD8e9Yksg5nfyaL523VJe) : ce que fait
  Estran, exigences `EF-*`.
- [Spécifications techniques](https://claude.ai/artifact/Fs9hkvAHekvzna9MTozQRb) : comment le
  construire, exigences `ET-*`.
- [Plan de développement par lots](docs/plan-developpement.md).
- [Décisions d'architecture](docs/adr/).

## Démarrage rapide

Prérequis : [uv](https://docs.astral.sh/uv/) (il installe Python 3.12 si besoin).

Sur macOS, le Python du système ou de Homebrew ne charge pas les extensions SQLite dont le
RAG a besoin (sqlite-vec) : faites `export UV_PYTHON_PREFERENCE=only-managed` avant
`uv sync` pour utiliser un Python géré par uv.

```sh
uv sync                                   # environnement et dépendances verrouillées
uv run estran --version
uv run estran plateforme                  # système détecté et dossier de données
uv run estran config verifier             # valide config/estran.yaml (+ .env s'il existe)
uv run estran modules                     # implémentations et plugins installés
uv run estran donnees initialiser --agent principal   # dossier de données et bases à jour
uv run estran donnees etat                # révision de schéma de chaque base
uv run estran donnees emplacement --deplacer /mnt/disque/estran   # déplacer toutes les données (ADR 0077)
uv run estran modeles verifier            # valide config/modeles.yaml et config/roles.yaml
uv run estran modeles lister              # modèles du registre et affectations
uv run estran modeles tester <nom>        # connexion, tokens, latence, capacités
```

### Premier lancement

L'assistant de premier lancement s'ouvre de lui-même dans l'interface (fenêtre de bureau ou
navigateur) tant que la configuration n'est pas terminée : affichage et langue, mot de
passe, profil de la machine, clé d'API (une seule suffit), premier agent, Telegram, premier
dossier de documents ; ou restauration d'une installation existante. Chaque étape se passe
et se reprend depuis la page « Configuration ».

```sh
uv run estran assistant --ouvrir          # l'assistant dans le navigateur de cette machine
uv run estran assistant --reseau          # sans écran : ouvert au réseau local, code à usage unique
```

Avec `--reseau`, la commande affiche l'adresse à ouvrir depuis un autre appareil et un code
d'accès ; le serveur s'arrête à la fin de l'assistant. Sans HTTPS, à réserver à un réseau de
confiance (sinon : tunnel SSH vers `estran assistant`, ADR 0043).

### Points de sauvegarde

L'état complet (kanban, boucles, actions, objets, configuration sans secrets) est versionné
dans un dépôt Git à part, `<données>/etat-estran`, sans que Git soit installé. Chaque point
est un commit étiqueté `sauvegarde/<date>-<nom>`.

```sh
uv run estran sauvegarde creer --nom "avant essai"   # point manuel (incrémental)
uv run estran sauvegarde lister
uv run estran sauvegarde comparer avant-essai <autre point>
uv run estran sauvegarde restaurer avant-essai        # sauvegarde l'état actuel d'abord
uv run estran sauvegarde restaurer avant-essai --agent principal   # un seul agent
uv run estran sauvegarde verrous                      # quelle machine fait tourner quel agent
```

Un export qui contiendrait une clé ou un mot de passe est bloqué ; un faux positif
s'autorise par son empreinte dans `etat-estran/.secrets-autorises`.

### Dépôt distant et migration entre machines

Le dépôt d'état s'envoie vers un dépôt GitHub **privé** (jeton à grain fin limité à ce dépôt)
ou vers un dossier (disque externe, NAS), depuis la page « Sauvegardes » ou en ligne de
commande. La mémoire, la bible et les archives sont chiffrées avant l'envoi ; la phrase de
récupération affichée à la liaison permet de tout restaurer ailleurs (ADR 0041). Les secrets
vont dans le trousseau du système (ou `<données>/coffre.json` sur une machine sans trousseau).

```sh
uv run estran depot relier https://github.com/<compte>/etat-estran --frequence quotidienne
uv run estran depot synchroniser                      # envoyer maintenant
uv run estran depot etat
```

Sur la nouvelle machine, même d'un autre système (Windows vers Raspberry Pi, ADR 0042) :

```sh
uv run estran migration cloner https://github.com/<compte>/etat-estran   # ou un dossier, un .zip
uv run estran migration analyser          # secrets manquants, chemins à réassocier, verrous
uv run estran migration importer --propositions --chemin "D:\Partage=/mnt/nas"
uv run estran migration exporter --sortie ~/estran-export.zip   # archive complète, sans secrets
```

L'import demande les secrets absents, réassocie les chemins, vérifie l'intégrité par réexport
et reconstruit les index (`estran rag reconstruire`). Un agent ne tourne que sur une machine à
la fois : un verrou expiré de l'ancienne machine se reprend par
`estran migration reprendre <agent>`.

### Démarrage automatique

```sh
uv run estran demarrage installer --simuler   # montre les fichiers et commandes, ne modifie rien
uv run estran demarrage installer             # lance Estran avec la machine, relance après crash
uv run estran demarrage etat
uv run estran demarrage desinstaller
sudo estran demarrage installer --mode systeme   # Raspberry Pi ou VPS : service systemd système
```

| Système | Méthode | Où |
| --- | --- | --- |
| Linux, Raspberry Pi | service systemd utilisateur + `loginctl enable-linger` (démarre à l'allumage) | `~/.config/systemd/user/estran.service` |
| Raspberry Pi, VPS (`--mode systeme`) | service systemd système, données dans `/var/lib/estran` | `/etc/systemd/system/estran.service` |
| macOS | LaunchAgent utilisateur (à l'ouverture de session) | `~/Library/LaunchAgents/io.github.guiguigeek.estran.plist` |
| Windows | tâche planifiée à l'ouverture de session, repli sur la clé Run | tâche « Estran » |

Par défaut, la commande lancée est `python -m estran superviseur`.

### Superviseur

```sh
uv run estran donnees initialiser --agent principal   # créer un agent
uv run estran superviseur                             # lancer les agents (Ctrl+C : arrêt propre)
uv run estran superviseur --etat                      # état du superviseur et de chaque agent
```

Le superviseur lance un processus par agent, le relance après un crash (délai croissant,
plafonné à 5 minutes), suspend un agent arrêté par le coupe-circuit et relit à chaud
`modeles.yaml`, `roles.yaml`, `politique.yaml` et `budgets.yaml`. Un seul superviseur tourne
par dossier de données. Son état est publié dans `superviseur.json`, à la racine du dossier
de données (ADR 0011).

### Journaux de débogage

Chaque processus (superviseur, agents, passerelle des modèles, interface, application de
bureau) écrit son journal dans `<données>/journaux/<processus>.log` et dans `telemetrie.db`
(ADR 0054). Niveaux : `TRACE`, `DEBUG`, `INFO`, `WARNING` (ou `WARN`), `ERROR`, `CRITICAL`,
réglables par composant dans la section `journal` de `estran.yaml`, ou à chaud pour une
durée limitée depuis la page « Débogage » de l'interface :

```bash
uv run estran journaux afficher --niveau WARN --depuis 2h       # avertissements et erreurs
uv run estran journaux afficher --composant estran.api --suivre # suivre un composant
uv run estran journaux niveau estran.superviseur DEBUG          # DEBUG pendant 60 min
uv run estran journaux niveau --retirer                         # retour à la configuration
```

La page « Débogage » filtre par niveau, composant, processus, agent, carte, trace, texte et
période, mêle les spans sur demande, exporte en JSON Lines et montre les fichiers de
`journaux/`, dont `bureau.log` (application de bureau) et `coeur-sortie.log`. Les erreurs
JavaScript de l'interface y apparaissent sous `estran.interface.client`.

### Contrôle : budgets, approbations, Telegram

`config/budgets.yaml` plafonne le coût et les tokens (carte, jour, mois, agent, projet) ;
`config/politique.yaml` dit quelles catégories d'actions sont autorisées, soumises à
approbation ou interdites, et quels outils chaque agent et chaque projet peut utiliser
(ADR 0019 à 0021).

Telegram (gratuit) : créer un bot avec @BotFather, mettre son jeton dans la variable
`TELEGRAM_JETON` (fichier `.env`), son identifiant numérique Telegram dans
`canaux.telegram.utilisateurs_autorises` et passer `actif: true` dans `estran.yaml`. Les
demandes d'approbation arrivent avec les boutons Approuver, Refuser et Modifier ; `/aide`
liste les commandes. L'e-mail sert de secours (section `canaux.email`).

```sh
uv run estran controle verifier                       # valider politique.yaml et budgets.yaml
uv run estran controle tester-canal                   # message d'essai par les canaux actifs
uv run estran controle commande /approbations         # toute commande, sans Telegram
uv run estran controle commande "/approuver <demande>"
uv run estran controle journal                        # vérifier le journal chaîné
```

### Tâches planifiées et déclencheurs

`config/planification.yaml`, relu à chaud par le superviseur, déclare des déclencheurs
(`cron`, `intervalle`, `webhook`, `fichier`, `message`, `manuel`) qui créent chacun une carte
dans le kanban d'un agent à partir d'un modèle de carte (ADR 0025 et 0026). Chaque tâche
affiche son coût mensuel estimé, rapporté au plafond mensuel de `budgets.yaml`. Les webhooks
arrivent sur un petit serveur local (`webhooks.actif`), signés HMAC-SHA256 avec un secret
partagé ; sur Telegram, `/declencheurs` liste les tâches et leur coût.

```sh
uv run estran planification verifier                  # valider planification.yaml
uv run estran planification lister                    # échéances et coût mensuel estimé
uv run estran planification declencher revue-du-matin # créer la carte maintenant
uv run estran planification signer depot corps.json   # signature pour un essai avec curl
```

### Recherche proactive

Quand aucune carte n'attend, un agent peut explorer les thèmes de ses projets déclarés dans
`config/proactif.yaml` (relu à chaud, ADR 0033) : outils de lecture seuls, budget quotidien
dédié, arrêt dès qu'une carte arrive. Chaque session laisse un rapport « Terminé » et des
propositions de cartes « Bloqué » : débloquez une proposition pour l'accepter, annulez-la
pour la refuser. Livré sans thème, donc inactif.

```sh
uv run estran proactif verifier                       # valider et voir les thèmes par agent
uv run estran proactif sessions --agent principal     # dernières sessions, coût du jour
```

### Interface web

```sh
cd ui && pnpm install && pnpm build && cd ..   # une fois (Node 22, pnpm 10)
uv run estran superviseur                      # sert aussi l'interface : http://127.0.0.1:8765/
uv run estran interface --ouvrir               # ou l'interface seule, sans commandes aux agents
```

Quatre écrans accessibles au clavier et aux lecteurs d'écran : agents (suspendre, reprendre,
envoyer un message), kanban, journal et apparence (thème, police pour la basse vision ou la
dyslexie, taille du texte, contraste). L'interface n'écoute que sur la machine elle-même ;
voir [ui/README.md](ui/README.md) et l'ADR 0015.

Pour le développement local, copier `.env.example` en `.env` (fichier jamais versionné). Toute
valeur de `estran.yaml` peut être surchargée par une variable `ESTRAN_<CHEMIN>`, les niveaux
étant séparés par deux soulignés : `ESTRAN_API__PORT=8800`. Les secrets ne sont jamais écrits
dans la configuration : on y référence seulement leur nom, la valeur vit dans le trousseau du
système.

## Vérifications

```sh
uv run pytest            # tests unitaires, conformité des contrats, architecture
uv run ruff check .      # lint
uv run ruff format .     # mise en forme
uv run mypy              # typage strict
```

L'intégration continue (GitHub Actions) doit rester gratuite. À chaque push et pull request,
elle lance le lint, le typage et les tests sur Linux x64 seulement, ce qui consomme le moins
du quota gratuit du dépôt privé. Les tests sur Linux arm64, Windows, macOS Apple Silicon et
macOS Intel sont dans le workflow « Multiplateforme », lancé à la main avant une fusion
importante. Sans moyen de paiement enregistré sur le compte GitHub, un quota épuisé bloque
les exécutions au lieu d'être facturé.

## Organisation du dépôt

```text
src/estran/
  core/          noyau : boucle, ordonnanceur, chargeur de modules, configuration, événements
  interfaces/    contrats versionnés des modules (protocoles typés) et erreurs typées
  modules/       implémentations par défaut, déclarées comme des plugins
  persistance/   bases SQLite, migrations Alembic, magasin d'objets, export déterministe
  api/           API locale HTTP et WebSocket (lot 1)
  cli.py         ligne de commande « estran »
config/          configuration par défaut et schémas JSON publiés
ui/              interface web TypeScript, React Aria (étape 1.8, enrichie au lot 5)
desktop/         application Tauri et installateurs (lot 5)
evals/           jeu de tâches de référence
tests/           unitaires, conformité, architecture (puis intégration, bout en bout)
docs/            plan de développement, décisions d'architecture (ADR)
```

Le noyau ne dépend que de `estran.interfaces`, jamais d'une implémentation : un test
automatique le vérifie (ET-ARC-01). Une implémentation, livrée avec Estran ou par un plugin,
se déclare par un point d'entrée Python dans le groupe `estran.modules` et précise la version
de contrat qu'elle implémente ; le chargeur refuse une version incompatible.

## Contribuer

- Une branche et une pull request par étape du plan, fusionnée seulement avec la CI verte et
  l'accord du propriétaire (la protection de `main` est payante sur un dépôt privé ; elle sera
  activée si le dépôt devient public).
- Chaque exigence couverte est citée par son identifiant (`EF-*`, `ET-*`) dans le code ou les
  tests, pour la matrice de traçabilité.
- Une décision d'architecture = un fichier dans `docs/adr/`.
- Le code, les commentaires et la documentation sont rédigés en français ; les noms
  techniques restent sans accents.

## Licence

Estran est distribué sous [licence Apache 2.0](LICENSE).
