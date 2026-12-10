# ADR 0043 : assistant de premier lancement, sur l'écran ou depuis le réseau

- Statut : proposée
- Date : 2026-12-09

## Contexte

EF-INS-03 à 06 : au premier lancement, un assistant graphique guide la configuration en
étapes courtes (langue, compte propriétaire, fournisseurs et clés, test de connexion,
profil matériel, premier agent, Telegram, première source RAG). Chaque étape peut être passée
et reprise ; un agent doit tourner en moins de dix minutes avec une seule clé ; chaque
vérification répond tout de suite, en français, avec la marche à suivre. EF-INS-05 : la
machine est détectée et le profil proposé, avec ce qui ne tournera pas localement.
EF-THM-11 : les réglages d'adaptation sont accessibles dès le premier écran et mémorisés.
EF-INS-09 et ET-PLT-06 : sans écran (VPS, Raspberry Pi), le même assistant s'ouvre dans le
navigateur d'un autre appareil, protégé par un code à usage unique affiché dans la console
ou le journal. L'application de bureau (ADR 0044) affiche l'interface web : l'assistant est
donc une partie de cette interface, pas un programme à part.

## Décision

1. **Une partie de l'interface web.** Le portail interroge `GET /api/assistant` avant la
   session : tant que l'assistant n'est pas terminé, il s'affiche à la place de
   l'application, dans la fenêtre Tauri comme dans un navigateur. Une étape par écran, la
   liste des étapes à côté (faite, passée, à faire) pour se repérer et revenir en arrière, le
   titre de l'étape focalisé à chaque changement, les résultats de vérification dans une
   région `status`. Tout passe par les composants React Aria déjà utilisés.
2. **État** dans `<racine>/assistant.json`, propre à la machine (jamais dans le dépôt
   d'état) : statut de chaque étape et fin de l'assistant. Une installation antérieure
   (`acces.json` présent sans `assistant.json`) est considérée comme configurée. La page
   « Configuration » montre l'état et rouvre l'assistant ; « Passer » est possible partout
   sauf pour le compte, qui protège l'accès (ADR 0038). Terminer passe les étapes restantes.
3. **Premier écran avant le mot de passe** : seuls `GET /api/assistant`,
   `POST /api/assistant/langue`, `PUT /api/assistant/etapes/accueil` et
   `GET|PUT /api/interface` répondent sans session, et seulement tant qu'aucun mot de passe
   n'existe. Les réglages d'adaptation s'appliquent à chaque changement, la suite de
   l'assistant se lit déjà avec. Le reste exige la session créée par le compte.
4. **Écrire la configuration sans perdre ses commentaires.** Les fichiers de `config/` sont
   commentés pour être lus ; PyYAML ne garde pas les commentaires. L'assistant remplace la
   seule portion de texte qui porte chaque valeur, retrouvée par `yaml.compose` (positions
   exactes) ; une clé absente est ajoutée en fin de dictionnaire ; le résultat est relu et
   doit contenir la valeur, sinon rien n'est écrit (`modules/assistant/yaml_edition.py`).
5. **Modèles avec une seule clé.** Une clé est essayée sur la liste des modèles du
   fournisseur (gratuit, sans génération), puis rangée dans le coffre (ADR 0041) sous le nom
   de secret du registre. Un serveur local (Ollama, vLLM, LM Studio) est essayé sur
   `/models`, son adresse et son modèle vont dans `modeles.yaml`. Les affectations de
   `roles.yaml` sont alors refaites avec les seuls modèles utilisables : léger du moins cher
   au plus cher, expert l'inverse, standard le deuxième plus cher d'abord ; les rôles annexes
   au léger, la validation au standard, le contrôleur d'approbation à un modèle différent de
   la validation s'il en existe un (ET-SEC-05). Avec la seule clé Anthropic, tout est
   affecté à Claude, au lieu de modèles locaux ou Gemini injoignables.
6. **Vérifications immédiates** (`modules/assistant/verifications.py`), toutes avec un délai
   de 10 s : clé d'API (Anthropic, Google, OpenAI), serveur local (modèle présent ou non),
   jeton Telegram (`getMe`), puis recherche de l'identifiant du propriétaire parmi ceux qui
   ont écrit au bot (`getUpdates`), dossier source (existe, se lit, n'est ni vide ni trop
   large). Chaque échec rend un message et une marche à suivre. Un quota atteint (429) compte
   comme une clé valide.
7. **Détection de la machine** par psutil, `nvidia-smi` s'il existe et la puce sur macOS :
   Raspberry Pi, Linux sans écran (serveur) ou ordinateur. Les limites sont dites en clair :
   modèle de langage local sans carte graphique de 8 Go, embedding sur Mac Intel, indexation
   lente sur Pi, mémoire faible, absence de réseau.
8. **Premier agent** créé par `GestionAgents` (ADR 0036) ; un agent déjà décrit dans
   `agents.yaml` (« principal » par défaut) garde ce profil. **Première source** inscrite
   dans `config/sources.yaml` (ADR 0042) puis indexée en tâche de fond, modèle d'embedding
   téléchargé au besoin ; l'assistant n'attend pas la fin.
9. **Restaurer** depuis l'étape « départ » : `recuperer`, `analyser`, `importer` de l'ADR
   0042, avec la phrase de récupération si le dépôt est chiffré, les chemins à réassocier
   proposés et les secrets manquants saisis. Réservé à une machine sans agent ; un dépôt
   d'état déjà créé par le démarrage est mis à la corbeille. Les index sont reconstruits en
   tâche de fond.
10. **Sans écran** : `estran assistant --reseau` écoute sur le réseau local (0.0.0.0 par
    défaut) le temps de l'assistant seulement. Un code de 8 caractères sans lettres
    ambiguës, valable 30 minutes, est imprimé (donc dans le journal du service) ; juste, il
    est consommé et un nouveau est imprimé ; cinq erreurs le remplacent. Il donne une
    invitation (cookie `HttpOnly`, `SameSite=Strict`) qui seule ouvre l'API depuis un autre
    appareil jusqu'au mot de passe ; ensuite, c'est la session ordinaire. Les noms d'hôte
    acceptés sont ceux de la machine (adresses, nom d'hôte, `.local`), contre le rebond DNS.
    À la fin de l'assistant, le serveur s'arrête : l'interface revient au bouclage seul
    (ET-SEC-06), à joindre par un tunnel SSH. Le superviseur journalise l'adresse de
    l'assistant tant qu'il n'est pas terminé.

## Conséquences

- Sans HTTPS, le code et le mot de passe traversent le réseau local en clair pendant
  l'assistant : l'interface le dit, la commande aussi ; à réserver à un réseau de confiance.
  Un tunnel SSH (`ssh -L 8765:127.0.0.1:8765`) avec `estran assistant` sans `--reseau` évite
  ce risque pour qui sait s'en servir.
- Seul le français est proposé ; l'étape « langue » écrit déjà `langue` dans `estran.yaml`.
- Les vérifications appellent les services réels : non testées dans le cloud de
  développement (pas de clés), elles le sont avec des transports simulés. À vérifier avec de
  vraies clés sur la machine de Guillaume.
- Changer de fournisseur plus tard refait les affectations seulement si l'assistant est
  rouvert ; une modification à la main de `roles.yaml` reste possible et n'est pas écrasée
  sans passer par l'étape « modèles ».
