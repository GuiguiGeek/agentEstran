# Guide de recette sur le matériel du propriétaire

Ce guide déroule, pas à pas, les essais que la CI ne peut pas faire : ils demandent un
Raspberry Pi 5, de vraies clés, un lecteur d'écran ou des comptes réels. Pour chaque essai :
la machine, les prérequis, les commandes à copier, le résultat attendu et où le noter.

Les résultats se notent dans la [fiche de résultats](resultats-materiel.md). Les rapports
JSON produits par les outils se rangent dans `docs/recette/rapports/` (voir
[Consigner les résultats](#consigner-les-résultats)).

## Sommaire

| # | Essai | Machine | Durée |
| --- | --- | --- | --- |
| 0 | [Préparer une machine](#0-préparer-une-machine) | toutes | 20 min |
| 1 | [Clé de signature et secrets GitHub](#1-clé-de-signature-des-mises-à-jour) | PC | 15 min |
| 2 | [Vraies clés d'API](#2-vraies-clés-dapi) | PC | 10 min |
| 3 | [Jeu de tâches réel](#3-jeu-de-tâches-de-référence-réel) | PC | 20 min |
| 4 | [Pi 5 : mesures et charge](#4-raspberry-pi-5--mesures-et-charge) | Pi 5 | 1 h 30 |
| 5 | [Pi 5 : endurance 72 h](#5-raspberry-pi-5--endurance-de-72-h) | Pi 5 | 3 jours |
| 6 | [Bot Telegram](#6-bot-telegram) | PC ou Pi | 15 min |
| 7 | [Boîte e-mail IMAP](#7-boîte-e-mail-imap) | PC | 15 min |
| 8 | [Clé WebAuthn](#8-clé-daccès-webauthn) | PC | 15 min |
| 9 | [Lecteurs d'écran et Luciole](#9-lecteurs-décran-rgaa-et-luciole) | PC, Mac | 3 h |

Ordre conseillé : 0, 1 et 2 d'abord ; lancer le 5 (72 h) dès que le 4 est bon ; faire 3, 6,
7, 8 et 9 pendant que le Pi tourne.

Coût : seuls les essais 3 et 5 appellent des modèles payants. Les plafonds de
`config/budgets.yaml` les bornent (2 $ par carte, 5 $ par jour, 50 $ par mois).

---

## 0. Préparer une machine

À faire une fois sur chaque machine (PC, Mac, Pi). Prérequis : Git, un compte GitHub qui
voit le dépôt privé.

**Raspberry Pi 5 seulement** : Raspberry Pi OS **64 bits** (Bookworm ou plus récent),
refroidissement actif, idéalement un SSD plutôt qu'une carte SD. Puis :

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git gh tmux
```

**Toutes les machines** :

```sh
# uv (installe aussi Python 3.12)
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows (PowerShell) :
#   irm https://astral.sh/uv/install.ps1 | iex

gh auth login            # dépôt privé
gh repo clone GuiguiGeek/agentEstran
cd agentEstran
uv sync
uv run estran --version
```

Sur macOS, avant `uv sync` : `export UV_PYTHON_PREFERENCE=only-managed` (le Python du
système ne charge pas les extensions SQLite du RAG).

**Interface web** (essais 4, 8 et 9) : il faut Node 22 et pnpm.

```sh
corepack enable          # fournit pnpm
cd ui && pnpm install && pnpm build && cd ..
```

Sur le Pi, si Node n'est pas installé, le plus simple est de construire sur le PC puis de
copier le résultat :

```sh
# depuis le PC, à la racine du dépôt
scp -r src/estran/api/statique \
  pi@<adresse-du-pi>:agentEstran/src/estran/api/
```

**Clés et jetons** : copier `.env.example` en `.env` à la racine du dépôt (jamais versionné)
et ne remplir que ce qui sert à l'essai du jour :

```sh
cp .env.example .env
nano .env                # ou tout éditeur
```

```sh
ANTHROPIC_CLE=sk-ant-...
GEMINI_CLE=...
TELEGRAM_JETON=123456:ABC...
EMAIL_LECTURE=mot-de-passe-d-application
```

Les commandes `estran` lisent `.env` depuis la racine du dépôt. Les outils
`evals/endurance/endurance.py` et `evals/performance/mesurer.py` lancent Estran ailleurs :
exporter alors les variables dans le terminal avant de les lancer :

```sh
set -a; . ./.env; set +a
```

Résultat attendu : `uv run estran --version` affiche la version, `uv run estran plateforme`
décrit la machine (sur le Pi : `linux`, `aarch64`, 4 processeurs).

---

## 1. Clé de signature des mises à jour

Machine : le PC. Sans cette clé, les installateurs sont construits sans mises à jour
automatiques (ADR 0045).

```sh
cd desktop
pnpm install
pnpm tauri signer generate -w ~/.tauri/estran.key
```

Choisir un mot de passe et le noter dans un gestionnaire de mots de passe. La commande crée
`~/.tauri/estran.key` (privée) et `~/.tauri/estran.key.pub` (publique).

**Sauvegarder la clé privée hors de la machine** (gestionnaire de mots de passe, clé USB
chiffrée). Perdue, plus aucune installation existante ne pourra être mise à jour.

Puis sur GitHub, créer d'abord l'environnement **publication** (*Settings > Environments >
New environment* : branche limitée à `main`, toi comme relecteur requis ; gratuit une fois le
dépôt public). Y ranger les deux secrets (section *Environment secrets*), et la clé publique
dans *Settings > Secrets and variables > Actions*, onglet *Variables*. En ligne de commande :

```sh
gh secret set TAURI_SIGNING_PRIVATE_KEY --env publication \
  -R GuiguiGeek/agentEstran < ~/.tauri/estran.key
gh secret set TAURI_SIGNING_PRIVATE_KEY_PASSWORD --env publication \
  -R GuiguiGeek/agentEstran          # saisir le mot de passe
gh variable set TAURI_UPDATER_PUBKEY \
  -R GuiguiGeek/agentEstran < ~/.tauri/estran.key.pub
```

Attention : `TAURI_UPDATER_PUBKEY` est une **variable** (onglet *Variables*), les deux autres
des **secrets de l'environnement publication** : rangés au niveau du dépôt, ils seraient
lisibles par tous les workflows.

Vérification : *Actions > Installateurs > Run workflow*, cible `linux-x64`, sans publier
(gratuit en minutes Linux). Ou :

```sh
gh workflow run installateurs.yml -R GuiguiGeek/agentEstran \
  -f cibles=linux-x64
```

Résultat attendu : le passage est vert et l'artefact contient, à côté du `.deb` et de
l'`.AppImage`, un fichier `.sig` pour chacun.

À noter dans la fiche : date, empreinte de la clé publique (première ligne de
`estran.key.pub`), lien du passage.

---

## 2. Vraies clés d'API

Machine : le PC. Prérequis : `.env` rempli (`ANTHROPIC_CLE`, `GEMINI_CLE`), ou les clés
saisies dans l'assistant (`uv run estran assistant --ouvrir`, étape « Clé d'API », qui les
range au trousseau du système).

```sh
uv run estran modeles verifier
uv run estran modeles lister
uv run estran modeles tester gemini-leger
uv run estran modeles tester claude-standard
uv run estran modeles tester claude-expert
```

`local-leger` vise un serveur Ollama sur une machine GPU (`serveur-gpu.local`) : ne le
tester que s'il existe ; sinon il se replie sur `gemini-leger`.

Résultat attendu : pour chaque modèle, connexion réussie, tokens comptés, latence affichée,
capacités annoncées (outils, sortie structurée…). Une erreur 404 sur l'identifiant veut dire
que le nom du modèle a changé chez le fournisseur : corriger `config/modeles.yaml` (les
identifiants datent du 8 décembre 2026).

À noter : latence de chaque modèle, erreurs éventuelles.

---

## 3. Jeu de tâches de référence réel

Machine : le PC. Prérequis : essai 2 réussi. Coût attendu : quelques dizaines de centimes
(9 tâches ; 0,02 $ estimés en simulé).

D'abord en simulé, gratuit, pour vérifier l'installation :

```sh
uv run estran taches evaluer evals/taches/taches-estran.yaml
```

Attendu : `Mode simule : réussite 100%`, 9 tâches « réussie ».

Puis en vrai, en gardant le rapport comme future référence :

```sh
mkdir -p docs/recette/rapports
uv run estran taches evaluer \
  evals/taches/taches-estran.yaml --reel \
  --sortie docs/recette/rapports/taches-reel.json
```

Résultat attendu : une ligne par tâche (réussie ou non, qualité, coût, latence, niveau du
routeur), puis la synthèse. Visé : au moins 8 tâches sur 9 réussies, les trois niveaux
(léger, standard, expert) utilisés, coût total sous 1 $.

Une tâche échouée n'est pas forcément un défaut d'Estran (le modèle a pu mal répondre) :
relancer seulement celle-là pour voir si c'est reproductible :

```sh
uv run estran taches evaluer \
  evals/taches/taches-estran.yaml --reel \
  --tache <nom-de-la-tache>
```

Les passages suivants (changement de modèle ou de consignes) se comparent à celui-ci :

```sh
uv run estran taches evaluer \
  evals/taches/taches-estran.yaml --reel \
  --reference docs/recette/rapports/taches-reel.json
```

À noter : réussite, qualité, coût, latence médiane ; garder `taches-reel.json`.

---

## 4. Raspberry Pi 5 : mesures et charge

Machine : le Pi 5, de préférence en SSH depuis le PC. Prérequis : essai 0 fait sur le Pi,
interface construite ou copiée.

### 4.1 État de la machine

```sh
uv run estran plateforme
free -m
vcgencmd measure_temp
vcgencmd get_throttled     # attendu : throttled=0x0
```

À noter : modèle et RAM du Pi (4, 8 ou 16 Go), carte SD ou SSD, température au repos.

### 4.2 Performances de la section 13.3

Modèles simulés, gratuit. Environ 30 minutes avec 100 000 portions RAG.

```sh
uv run python evals/performance/mesurer.py \
  --json docs/recette/rapports/perf-pi.json
```

Le tableau final compare chaque mesure à la cible PC et à la cible Pi 5. Cibles Pi
attendues : démarrage jusqu'au tableau de bord sous 15 s, RAM du cœur pour 2 agents sous
1 024 Mo, surcoût du harnais sous 300 ms par tour. La recherche RAG manquait déjà sa cible
sur PC (794 ms pour 500 visés) : noter la valeur du Pi telle quelle.

L'embedding n'est mesuré que si le modèle local est téléchargé :

```sh
uv run estran rag modele telecharger
uv run python evals/performance/mesurer.py \
  --seulement embedding rag \
  --json docs/recette/rapports/perf-pi-rag.json
```

### 4.3 Rappel@10 du RAG sur le Pi

```sh
uv run estran rag indexer --dossier . --nom estran
uv run estran rag evaluer evals/rag/questions-estran.yaml
```

Attendu : le rappel@10 affiché ; noter aussi la durée d'indexation (`time` devant la
commande si besoin).

### 4.4 Test de charge

Modèles simulés, gratuit. 200 cartes d'un coup sur 2 agents ; une à deux heures sur le Pi.
Le lancer dans `tmux` pour qu'une coupure SSH ne l'arrête pas :

```sh
tmux new -s charge
uv run python evals/endurance/endurance.py charge \
  --cartes 200 --agents 2 \
  --rapport docs/recette/rapports/charge-pi.json
# se détacher : Ctrl-b puis d ; revenir : tmux attach -t charge
```

Dans un second terminal, surveiller la mémoire et la chauffe :

```sh
watch -n 30 'free -m; vcgencmd measure_temp'
```

Résultat attendu (résumé imprimé à la fin) :

```
✓ aucune action en double
✓ chaque agent tué a été relancé
✓ aucune carte bloquée
✓ points de sauvegarde automatiques créés
✓ RAM sous 1024 Mo pour 2 agents (EF-QUA-02)
```

Repère sur un PC x86 (10 déc.) : 20 cartes, toutes terminées, RAM maximale 890 Mo. La marge
sous 1 Go est faible : sur le Pi, la ligne RAM peut passer en ✗. Ce n'est pas bloquant
pour la suite, mais à noter avec la valeur maximale : c'est le chiffre qui décidera du
partage de LiteLLM entre agents.

À noter : débit (cartes par minute), latence p50 et p95, RAM maximale et médiane,
processeur moyen, température maximale, chaque verdict.

---

## 5. Raspberry Pi 5 : endurance de 72 h

Machine : le Pi 5. Prérequis : essai 4.4 réussi, Pi sur secteur fiable, refroidi, réseau
stable.

### 5.1 Répétition d'une heure, gratuite

```sh
tmux new -s endurance
uv run python evals/endurance/endurance.py endurance \
  --duree 1h --cadence 5m --crash 20m \
  --rapport docs/recette/rapports/endurance-1h.json
```

Attendu : tous les verdicts ✓ (sauf peut-être la RAM, voir 4.4), au moins deux crashs
provoqués et repris.

### 5.2 Configuration de recette, modèles économes

Pour que 72 h de travail réel coûtent peu, préparer une copie de la configuration où les
rôles légers passent par Gemini Flash-Lite plutôt que par le serveur GPU :

```sh
cp -r config ~/config-recette
sed -i 's/local-leger/gemini-leger/g' \
  ~/config-recette/roles.yaml
uv run estran modeles \
  --modeles ~/config-recette/modeles.yaml \
  --roles ~/config-recette/roles.yaml verifier
```

Si une machine GPU avec Ollama tourne vraiment sur le réseau, garder `config/` telle quelle.

### 5.3 Passage de 72 h

```sh
tmux new -s endurance
set -a; . ./.env; set +a
uv run python evals/endurance/endurance.py endurance \
  --duree 72h --agents 2 --cadence 15m --crash 6h \
  --reel --config ~/config-recette \
  --dossier ~/estran-endurance \
  --rapport docs/recette/rapports/endurance-72h.json
```

- `--cadence 15m` : une carte par agent tous les quarts d'heure, soit environ 576 cartes.
  Avec `5m` (valeur par défaut), trois fois plus de cartes et de coût.
- `--crash 6h` : un agent tué sans prévenir toutes les 6 heures (12 crashs).
- `--dossier` garde l'installation pour l'examiner après coup.
- Le plafond de 5 $ par jour de `budgets.yaml` borne la dépense à 15 $ ; s'il est atteint,
  des cartes attendent et le verdict « aucune carte bloquée » peut passer en ✗ : le noter,
  ce n'est pas un défaut.

Pendant les 3 jours, de temps en temps (y compris depuis le téléphone en SSH) :

```sh
tmux attach -t endurance          # relevés en cours
free -m; vcgencmd measure_temp
vcgencmd get_throttled
uv run estran superviseur --etat \
  --racine ~/estran-endurance/donnees
```

Résultat attendu à la fin :

- RAM d'Estran sous 1 024 Mo pour 2 agents, pente sous 5 Mo/h après la première heure
  (« pas de fuite mémoire ») ;
- les 12 crashs repris, aucune action en double ;
- des points de sauvegarde automatiques créés ;
- erreurs du superviseur : 0, ou chacune expliquée (voir
  `~/estran-endurance/superviseur.log`) ;
- aucune erreur de compaction du contexte dans le journal.

À noter : les six verdicts, RAM max, médiane et pente, cartes créées et terminées, coût réel
(page « Coûts » ou `/budget`), température max, `get_throttled` à la fin.

---

## 6. Bot Telegram

Machine : le PC ou le Pi. Prérequis : l'application Telegram sur le téléphone.

1. Dans Telegram, écrire à **@BotFather** : `/newbot`, choisir un nom et un identifiant
   finissant par `bot`. Copier le jeton dans `.env` : `TELEGRAM_JETON=...`.
2. Écrire un message quelconque au nouveau bot, puis retrouver son identifiant numérique
   de propriétaire (sans passer par un bot tiers) :

   ```sh
   set -a; . ./.env; set +a
   curl -s "https://api.telegram.org/bot$TELEGRAM_JETON/getUpdates" \
     | grep -o '"from":{"id":[0-9]*'
   ```

   L'assistant (`uv run estran assistant --ouvrir`, étape Telegram) fait les mêmes
   vérifications et retrouve l'identifiant tout seul.
3. Dans `config/estran.yaml` (copie locale, ne pas pousser), section `canaux.telegram` :

   ```yaml
   telegram:
     actif: true
     secret_jeton: telegram_jeton
     utilisateurs_autorises: [123456789]
   ```

4. Vérifier puis envoyer un message d'essai :

   ```sh
   uv run estran controle tester-canal
   ```

   Attendu : le message d'essai arrive dans Telegram.
5. Lancer Estran (`uv run estran superviseur`) et, depuis Telegram : `/aide`, `/statut`,
   `/tache Essai Vérifier Telegram`, `/kanban`, `/budget`, `/pause`, `/reprise`.
   Attendu : chaque commande répond ; la carte créée apparaît dans le kanban de l'interface.
6. Sécurité : depuis un **autre** compte Telegram (ou demander à un proche), écrire au bot.
   Attendu : aucune réponse, aucune action.
7. Approbation : donner une tâche qui demande une action soumise à approbation (selon
   `config/politique.yaml`). Attendu : la demande arrive dans Telegram ; `/approuver`
   et `/refuser` fonctionnent.

À noter : chaque étape réussie ou non, délai entre la commande et la réponse.

---

## 7. Boîte e-mail IMAP

Machine : le PC. Prérequis : une boîte e-mail avec IMAP activé et un **mot de passe
d'application** (Gmail, Outlook, Fastmail le proposent ; jamais le mot de passe principal).
Le connecteur est en lecture seule : il ne modifie ni ne marque rien.

```sh
# dans .env : EMAIL_LECTURE=mot-de-passe-d-application
uv run estran rag modele telecharger      # une fois
uv run estran rag indexer \
  --email imaps://imap.exemple.fr \
  --utilisateur moi@exemple.fr \
  --secret email_lecture \
  --jours 30 --nom boite-essai
```

Remplacer l'hôte (Gmail : `imap.gmail.com`, Outlook : `outlook.office365.com`).

```sh
uv run estran rag sources
uv run estran rag chercher \
  "un sujet d'un e-mail récent" --source boite-essai
```

Résultat attendu :

- l'indexation se termine sans erreur et `rag sources` montre la boîte ;
- la recherche retrouve le bon e-mail parmi les premiers résultats, avec sa date ;
- dans le client e-mail, aucun message n'est passé en « lu » ni déplacé ;
- un mauvais mot de passe donne une erreur claire, sans le mot de passe dans le message.

Nettoyage :

```sh
uv run estran rag retirer boite-essai
```

Attendu : la source disparaît de `rag sources`, la recherche ne trouve plus rien.

Bonus, canal e-mail de secours (envoi SMTP) : renseigner `canaux.email` dans
`config/estran.yaml`, `EMAIL_MOT_DE_PASSE` dans `.env`, puis
`uv run estran controle tester-canal`.

À noter : fournisseur, nombre de messages, durée d'indexation, qualité de la recherche.

---

## 8. Clé d'accès WebAuthn

Machine : le PC (Windows Hello, Touch ID, clé USB ou NFC, ou téléphone). Prérequis :
interface construite (essai 0).

```sh
uv run estran donnees initialiser --agent principal
uv run estran interface --mot-de-passe   # créer le mot de passe
uv run estran interface --ouvrir
```

L'adresse doit être `http://localhost:8765/` (pas `127.0.0.1`) : les navigateurs refusent
les clés d'accès sur une adresse IP, et l'interface redirige d'elle-même.

1. Se connecter avec le mot de passe.
2. Page **Configuration**, section « Clés d'accès » : nommer la clé (« Clé USB »), puis
   « Inscrire une clé d'accès ». Suivre la fenêtre du navigateur.
   Attendu : la clé apparaît dans « Clés inscrites ».
3. Se déconnecter, puis « Se connecter avec une clé d'accès ».
   Attendu : connexion sans mot de passe.
4. Recommencer avec un deuxième type d'authentificateur si possible (empreinte, téléphone
   par QR code avec Bluetooth actif).
5. Retirer une clé (avec confirmation), puis tenter de se connecter avec : attendu,
   refus.
6. Navigateurs à essayer : Firefox, Chrome ou Edge, Safari sur Mac.

À noter : type d'authentificateur, navigateur, système, chaque étape réussie ou non.

---

## 9. Lecteurs d'écran (RGAA) et Luciole

Machines : Windows (NVDA, gratuit), macOS ou iPhone (VoiceOver, intégré), Linux (Orca,
intégré à GNOME). JAWS est payant : son mode démonstration de 40 minutes suffit pour un
contrôle rapide, sinon s'en passer. Prérequis : interface construite (essai 0).

### 9.1 Ouvrir l'interface de démonstration

Elle est remplie d'agents, de cartes dans tous les états, d'alertes et de journaux, sans
rien lancer :

```sh
uv run python ui/e2e/serveur_demo.py --port 8799
```

Ouvrir `http://localhost:8799/`. La page « Plan du site » (lien en pied de page) liste
toutes les pages à parcourir.

### 9.2 Les 11 critères à vérifier

Pour chacun, parcourir au moins : Agents, Kanban, Tableau de bord, Configuration (un
formulaire), Journal, Apparence, et une fenêtre de suppression. Statut à rendre : C
(conforme), NC (non conforme, noter la page et le défaut) ou NA.

| Critère | Comment vérifier | Attendu |
| --- | --- | --- |
| 7.1 Scripts compatibles | Au lecteur d'écran : menus, onglets, boutons, cases, fenêtres, déplacer une carte du kanban, approuver une demande | Nom, rôle et état annoncés ; changements annoncés |
| 8.2 Code valide | Outils de développement, copier le `<html>` rendu, coller dans [validator.w3.org/nu](https://validator.w3.org/nu/#textarea) | Aucune erreur (avertissements admis) |
| 8.7 Changements de langue | Créer une carte en anglais ; l'écouter au lecteur | Noter si la prononciation gêne la compréhension |
| 9.3 Listes | NVDA : touche L ; VoiceOver : rotor « Listes » | Chaque liste regroupe des éléments de même nature |
| 10.2 Sans styles : contenu | Firefox : *Affichage > Style de la page > Aucun style* | Aucune information perdue |
| 10.3 Sans styles : ordre | Même réglage | L'ordre de lecture reste compréhensible |
| 10.8 Contenus cachés | Mode lecture du lecteur d'écran, panneaux repliés | Rien de caché n'est lu ; rien d'utile n'est sauté |
| 10.9 et 10.10 Forme, taille, position | Relire les consignes et états | Aucune info donnée seulement par la forme, la taille ou la place |
| 12.8 Ordre de tabulation | Tab et Maj+Tab sur chaque page | Ordre logique, focus toujours visible |
| 13.5 Contenus cryptiques | Journal, Observation, reçus : identifiants techniques | Noter si une alternative manque là où l'identifiant porte du sens |

### 9.3 Police Luciole

1. Télécharger l'archive sur <https://www.luciole-vision.com/>.
2. Copier `Luciole-Regular.ttf`, `Luciole-Bold.ttf`, `Luciole-Regular-Italic.ttf`,
   `Luciole-Bold-Italic.ttf` et le fichier de licence dans
   `src/estran/themes/polices/luciole/`.
3. Vérifier :

   ```sh
   uv run pytest tests/api -k polices
   ```

4. Relancer l'interface, page **Apparence**, « Police : lisibilité ». Attendu : le texte
   passe en Luciole (outils de développement, onglet « Police » ou « Fonts » de l'élément :
   `Luciole`, et non `Atkinson Hyperlegible`).

La licence CC BY 4.0 permet de verser ces fichiers au dépôt (avec la licence) : ils
serviront alors à tout le monde.

À noter : pour chaque critère, le statut, le lecteur et le navigateur utilisés, et les
défauts trouvés.

---

## Consigner les résultats

1. Remplir la [fiche de résultats](resultats-materiel.md) au fil des essais (sur GitHub,
   le crayon d'édition marche aussi depuis un téléphone).
2. Ranger les rapports JSON dans `docs/recette/rapports/` (déjà le cas avec les commandes
   ci-dessus).
3. Pousser sur une branche et ouvrir une PR :

   ```sh
   git switch -c recette/materiel
   git add docs/recette
   git commit -m "Recette matériel : résultats"
   git push -u origin recette/materiel
   ```

4. Ou plus simple : coller les résumés imprimés par les outils dans le projet, et Claude
   fera la PR.

Après la recette, Claude met à jour ce qui en dépend : statuts des 11 critères dans
`docs/accessibilite/grille-rgaa-4.1.2.yaml`, chiffres de la déclaration et de la page
« Accessibilité » (`tests/conformite/test_rgaa.py` vérifie qu'ils concordent), et le rapport
[lot-7.md](lot-7.md).
