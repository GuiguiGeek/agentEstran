# Journal des modifications

Format inspiré de [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) ; versionnement
sémantique du produit, des contrats de modules et du format du dépôt d'état (ET-QUA-03).

## [Non publié]

### Ajouté

- Preuves des souvenirs attribués au propriétaire (ADR 0095) : une préférence, consigne ou
  décision du propriétaire doit citer mot pour mot ses paroles (messages, carte qu'il a
  créée, `Carte.demande` pour l'accueil conversationnel) ; le serveur vérifie toute citation.
  Citation inventée (page web, résultat d'outil) : rejet visible ; souvenir attribué sans
  citation : file de validation, motif `sans_preuve`. Les faits et leçons appris du travail
  restent écrits sans revue.
  Réglages `memoire.preuves_exigees` et `memoire.preuve_longueur_min`. Page Connaissances :
  bloc « À valider » avec citations, Accepter / Refuser, et « Écartés faute de preuve » ;
  API `/api/agents/{agent}/memoire/validations`. Contrat `Curateur` 0.3.0, migration agent
  `0009`.
- Leçons opérationnelles (ADR 0088) : un souvenir de nature « leçon » (correction
  réutilisable, convention d'outil) ne perd pas de priorité avec l'âge, dans la limite de
  `memoire.part_lecons_max` du budget d'injection (40 %). Le curateur peut en proposer ;
  `estran memoire lister|ajouter|modifier --nature lecon`, filtre `nature` de l'API, mention
  « leçon » dans la page Connaissances. Contrat `Memoire` 0.3.0, migration agent `0007`.
- Sous-agents sur arbres git éphémères (ADR 0094, issue #135) : sur un dépôt préparé, chaque
  sous-agent travaille dans son propre `git worktree` (branche `estran/sa-<mission>`, `.git`
  hors du bac à sable), supprimé en fin d'épisode ; l'épisode rend branche, commits et
  fichiers, sans rien publier. Nouvel outil `git_integrer` : après relecture par `git_etat`
  (paramètre `branche`), fusion sur la branche du parent puis tests dans le bac à sable,
  annulée s'ils échouent.
- Tiroirs d'outils (ADR 0091, issue #134) : le modèle reçoit d'abord le noyau (fichiers,
  exécution, mémoire, plan, compétences, notification) et ouvre à la demande, par
  `ouvrir_tiroir`, les tiroirs `web`, `git`, `rag`, `coordination` ou `mcp:<serveur>` permis
  par la politique, pour le reste de la tâche. `boucle.outils_par_tiroirs: false` garde
  l'ancien mode (tous les outils à chaque tour).
- Plan coché et mémo de l'agent (ADR 0087, issue #137) : outil `plan` pour tenir ses
  étapes (à faire, en cours, fait) et un mémo court (décisions, chemins, pièges), gardés dans
  le point de reprise et remis en fin de contexte à chaque appel du modèle, hors historique :
  ils survivent à la compaction et à un redémarrage. La conversation affiche le plan en direct.
- Questions non bloquantes (ADR 0092, issue #138) : l'outil `interpeller_proprietaire`
  pose une question d'arbitrage (avec sa catégorie d'engagement) sans figer la carte ; elle
  s'affiche dans « En attente de vous », dans le fil de la conversation et sur le canal
  (`/repondre <demande> <réponse>`), et la réponse revient à l'agent au tour suivant. Sans
  réponse dans le délai, l'agent est prévenu et choisit l'option prudente.
- Carte du kanban simplifiée (ADR 0085) : le titre ouvre la conversation, une ligne dit ce
  qui se passe (« Écrit rapport.md », « Résultat livré »), le premier fichier produit est
  nommé ; priorité et tentative n'apparaissent que si elles sortent de l'ordinaire. Les
  commandes (conversation, détail, déplacer) passent dans un menu « Actions ».
- Épopées du kanban (ADR 0093, issue #139) : un objectif de plusieurs cartes dont le statut
  (à faire, en cours, bloquée, terminée) et l'avancement se calculent toujours des cartes ;
  une épopée peut en attendre une autre, et ses cartes ne démarrent qu'après. Section
  « Épopées » de la page Kanban, API, `estran epopees`. Contrat `Epopees` 0.1.0, migration
  agent `0008`.
- Équipage (ADR 0083) : la barre latérale dit ce que fait chaque agent (« Écrit
  docs/adr/0083.md », « Attend votre accord : … », « Au repos ») et mène à la conversation de
  sa tâche ; résumé dans la barre du haut sur téléphone. « Travaux en cours » montre par
  défaut tous les agents, avec un filtre par agent.
- Interface adaptative (ADR 0082) : sur téléphone, barre du haut compacte et navigation dans
  un tiroir, colonnes du kanban repliables ; sur tablette, rail d'icônes ; sur bureau, barre
  latérale complète. Bouton « Réduire le menu » (libellés en info-bulle), choix mémorisé
  dans le navigateur.
- Fichiers produits (ADR 0084) : chaque fichier écrit par une tâche a son aperçu dans la
  page (texte, CSV en tableau, image), « Ouvrir avec l'application » (confirmation pour un
  programme), « Afficher dans le dossier » et « Télécharger », dans la conversation comme
  dans le détail ; routes `…/fichier/brut` et `…/fichier/ouvrir`.
- Icônes marines (ADR 0081) : jeu maison au trait (`ui/src/icones/`), à la couleur et à la
  taille du texte, toujours doublé d'un libellé ou d'un nom accessible ; la navigation
  principale, « Nouvelle conversation » et « Paramètres et technique » les portent.
- Accueil conversationnel (ADR 0078) : on écrit une demande sur l'accueil et Estran répond
  dans un fil ; chaque tâche confiée y est suivie en direct (état, dernières actions, accords
  demandés avec consigne en cas de refus, résultat, fichiers produits) jusqu'à son résultat,
  et la suite d'une conversation va à la tâche en cours ou crée une tâche qui reprend le
  contexte. « Conversations récentes » avec recherche dans la barre latérale, page
  « Conversations », agent modifiable tant que la tâche n'a pas commencé, conversation
  vocale. « Travaux en cours » ne montre plus que les tâches actives. Migration commune 0009
  (tables `conversation` et `echange_conversation`), routes `/api/conversations`.
- Emplacement des données au choix (ADR 0077) : page « Emplacement des données » (chemin,
  taille, place libre, « Ouvrir le dossier », déplacement vers un autre dossier ou disque avec
  vérification), étape de l'assistant de premier lancement, question de l'installateur
  Windows, commande `estran donnees emplacement`. Le choix est noté dans `emplacement.txt` du
  dossier par défaut ; le déplacement se fait Estran arrêté, copie vérifiée avant de supprimer
  l'ancien dossier ; l'application de bureau relance le cœur d'elle-même (code de sortie 75).

- Barre latérale (ADR 0064, complément) : liste « Récents » des cinq dernières demandes et
  jauge « Ce mois » de la dépense face au plafond mensuel ; route `GET /api/menu`.
- Dialogue vocal (ADR 0074) : bouton « Dicter » dans la zone de demande (transcription par
  un serveur Whisper local réglé dans Apparence > Voix, sinon par le navigateur), bouton
  « Écouter la réponse » et mode conversation (envoi à la fin de la dictée, réponse lue par
  les voix du système) ; route `POST /api/voix/transcrire`, section `voix` d'`interface.yaml`.
- Consignes et limites selon le modèle (ADR 0075) : `profil` par entrée du registre
  (`guide` par défaut pour un modèle local, `standard`, `autonome`) et `consignes` propres au
  modèle ; méthode pas à pas, 80 tours, 3 relances et 600 s par appel pour un modèle guidé ;
  compétence livrée « travailler-sur-un-depot » ; critères par défaut des cartes issues
  d'une issue GitHub.
- Nouvelle navigation (ADR 0064) : barre latérale avec « Nouvelle demande » et six entrées
  d'usage courant (Accueil, Travaux en cours, Tâches planifiées, Connaissances, Bible des
  projets, Agents) ; réglages et outils techniques regroupés sous « Paramètres et technique »
  (Utilisation, Données, Technique). L'accueil réunit la demande, « En attente de vous » et les
  agents ; l'état du superviseur passe sur la page Agents. Filtres de la bible et dépôt distant
  en grille.
- Tâches confiées par des issues GitHub (ADR 0071) : déclencheur `github` qui relève les
  issues ouvertes d'un dépôt portant une étiquette et écrites par un auteur autorisé, crée
  une carte par issue, accuse réception dans l'issue puis y publie le résultat de la carte.
- Tout faire par une demande (ADR 0073) : la zone « Nouvelle demande » répond aux questions
  sur l'installation et propose des actions décrites en clair (tâches planifiées, agents,
  sources, bible, réglages, sauvegardes, cartes), vérifiées à blanc et exécutées seulement
  une fois cochées ; routes `POST /api/demandes` et `POST /api/demandes/executer`.
- Tâches planifiées en clair (ADR 0072) : chaque tâche dit d'abord ce qu'elle fera (carte
  créée, consignes, critères, agent, projet, quand, en français courant) ; fiche détaillée
  `#/planification/<nom>`, création (`#/planification/nouvelle`), modification, activation,
  lancement et suppression depuis l'interface ; routes `/api/planification/declencheurs`.
- Outils git (ADR 0070) : `git_preparer`, `git_etat`, `git_enregistrer` et `git_publier`
  travaillent sur un dépôt déclaré dans `outils.yaml` (section `depots`) : branche
  `estran/…`, commit refusé s'il contient une clé, push sans forcer et demande de fusion
  ouverte sur GitHub ; jeton limité lu dans le coffre ; dossier `.git` gardé hors du bac à
  sable.
- Demandes en langage courant (ADR 0059) : bouton « Nouvelle demande » sur chaque page et
  zone de saisie sur l'accueil ; un modèle de répartition (rôle `repartition`, à défaut
  `classement`) propose l'agent le plus adapté d'après l'annuaire et prépare la carte
  (titre, projet, priorité, critères) ; on change d'agent ou retouche la carte avant
  l'envoi. `@nom` vise un agent. Route `POST /api/demandes/proposer`, page `#/kanban/<agent>`.
- Fenêtre « Nouvelle carte » repensée (ADR 0063) : titre et consignes d'abord, agent, projet
  proposé, échéance en clair, critères en étiquettes, priorité en boutons ; niveau, budget,
  validation et sources à consulter dans « Réglages avancés ». Champ « Sources à consulter »
  des tâches planifiées, ajouté aux consignes de chaque carte. Agents, projets, modèles et
  niveaux de l'installation proposés dans les formulaires de configuration.
- Formulaires de configuration repensés (ADR 0063) : l'essentiel d'abord dans une grille,
  un seul volet « Réglages avancés » replié, tâches planifiées, modèles et agents en liste +
  fiche, horaire saisi en jours et heure plutôt qu'en cron, priorité en boutons, listes en
  étiquettes, libellés et aides en français courant.
- Détail d'une carte (ADR 0060) : bouton « Détail » sur les cartes du kanban et de la bible,
  fenêtre à onglets avec le résultat, les tentatives et leurs validations (historique des
  tours compris), les fichiers écrits (contenu affichable), les notifications envoyées, les
  demandes d'approbation, les délégations et les sous-agents ; routes
  `GET /api/agents/{agent}/cartes/{id}/detail` et `…/fichier`.
- Livrable visible et boucle qui aboutit avec un petit modèle (ADR 0057) : résultat de la
  carte gardé dans le reçu, affiché sur la carte conclue et dans le reçu avec l'historique
  des tours (y compris pour les cartes déjà terminées) ; « tentative N sur M » sur une carte
  relancée ; consignes plus nettes (le livrable va dans la réponse finale, une notification
  n'en est jamais un) ; relance unique d'une réponse finale sans livrable
  (`boucle.relances_livrable_max`) ; `notifier_proprietaire` ne passe plus par le contrôleur
  indépendant, dont la consigne juge une étape et non la tâche entière ; appels d'outils
  écrits en texte (`<tool_call>`) et raisonnement `<think>` des modèles locaux reconnus.
- Robustesse sous Windows (ADR 0053) : appels HTTPS vérifiés avec les certificats du
  système (`truststore`), pour les proxys et antivirus d'entreprise qui inspectent le HTTPS ;
  erreurs expliquées partout (causes possibles, résolution de chacune, détail technique),
  dans l'assistant comme dans l'interface ; limite d'erreur par page (une page qui plante ne
  bloque plus la navigation) et erreurs de l'interface remontées au Journal
  (`interface.erreur`) ; lectures répétées tracées seulement si lentes ou en erreur
  (`telemetrie.operations_discretes`) ; kanban partagé regardé toutes les 15 s
  (`limites.intervalle_kanban_partage_s`) ; fréquences d'actualisation de l'interface
  réglables dans Apparence ; fenêtre de bureau ouverte sur `localhost` (clés d'accès).
- Modèles locaux proposés selon la machine (ADR 0055) : selon la mémoire, le processeur et
  la carte graphique détectés, l'assistant et Configuration > Registre de modèles proposent
  des modèles gratuits servis par Ollama, du plus petit (Qwen 3.5 0,8 B, qui tourne sur un
  Raspberry Pi) aux modèles à experts pour serveur, avec la mémoire nécessaire et la vitesse
  estimée ; téléchargement par Ollama en un clic, ajout et vérification dans `modeles.yaml`.
- Passerelle des modèles (ADR 0052) : le superviseur lance un seul processus qui charge
  LiteLLM pour tous les agents et sous-agents de la machine, qui l'appellent en local avec
  un jeton tiré à chaque démarrage ; relancée après un crash, sans état, erreurs typées
  conservées ; `superviseur.passerelle_modeles: false` rétablit LiteLLM dans chaque agent.
  Les processus d'agents n'importent plus la CLI complète, l'API web ni Alembic. Passage de
  charge à 2 agents : RAM d'Estran de 938 Mo à 643 Mo (ET-PLT-03, EF-QUA-02).
- Guide de recette matériel (`docs/recette/guide-materiel.md`) et fiche de résultats :
  essais pas à pas sur le Raspberry Pi 5 (mesures, charge, endurance de 72 h), jeu de
  tâches réel, clés d'API, Telegram, IMAP, WebAuthn, lecteurs d'écran et Luciole, clé de
  signature des mises à jour.
- Assistant de premier lancement, lot 5 (ADR 0043) : partie de l'interface web, dans la
  fenêtre de bureau ou un navigateur ; réglages d'adaptation et langue dès le premier écran,
  avant le mot de passe ; compte propriétaire ; nouvelle installation ou restauration depuis
  un dépôt GitHub, un dossier ou une archive d'export ; machine détectée et profil proposé
  avec ce qui ne tournera pas ici ; clés d'API essayées sans frais puis rangées au coffre,
  serveur de modèles local vérifié, `roles.yaml` refait avec les seuls modèles utilisables ;
  premier agent ; bot Telegram vérifié et identifiant du propriétaire retrouvé ; première
  source de documents vérifiée puis indexée en arrière-plan. Chaque étape se passe et se
  reprend (page « Configuration ») ; les fichiers de `config/` sont modifiés sans perdre
  leurs commentaires. `estran assistant --reseau` ouvre l'assistant au réseau local pour
  une installation sans écran, protégé par un code à usage unique, et s'arrête à la fin
  (EF-INS-03 à 06, 09, EF-THM-11, ET-PLT-06).
- Application de bureau et installateurs (lot 5, ADR 0044 et 0045) : application Tauri 2
  (`desktop/`) qui lance le cœur gelé par PyInstaller comme processus compagnon, le relance
  après un crash et affiche un état clair s'il ne répond pas ; icône de barre système avec
  état des agents, approbations en attente et alertes, notification des nouvelles
  approbations ; jeton `<racine>/bureau.jeton` et routes `/api/bureau/*` (résumé, point de
  sauvegarde avant mise à jour, arrêt propre) ; commandes `estran bureau preparer` et
  `estran bureau exporter` ; mises à jour signées (minisign) avec point de sauvegarde
  préalable et retour à la version précédente ; désinstallation qui conserve ou exporte les
  données ; workflow manuel « Installateurs » (NSIS, DMG, AppImage, .deb, .rpm, .deb arm64,
  `latest.json`, `SHA256SUMS`) et workflow « Application de bureau » (clippy, tests, axe-core)
  (EF-GUI-01, EF-INS-01, 02, 07, 08, ET-PLT-01, 02, 05, ET-ACC-06).
- Migration entre machines, lot 5 (ADR 0041, 0042) : coffre des secrets (trousseau du
  système par `keyring`, repli `<données>/coffre.json` en 0600) ; dépôt d'état relié à un
  dépôt GitHub privé ou à un dossier, depuis la page Sauvegardes ou `estran depot`, avec
  fréquence d'envoi, objets LFS par l'API batch et miroir chiffré AES-SIV de la mémoire, de
  la bible et des archives (phrase de récupération) ; `estran migration cloner | analyser |
  importer | exporter | reprendre` (secrets manquants, chemins réassociés entre Windows,
  macOS, Linux et Raspberry Pi, contrôle d'intégrité, archive `.zip` pour la
  désinstallation) ; verrous d'instance pris par le superviseur au lancement de chaque agent ;
  sources RAG inscrites dans `config/sources.yaml` et `estran rag reconstruire`
  (EF-VER-06, 07, EF-MIG-01 à 05, ET-SEC-01, ET-SAV-05). Dépendances : `keyring`,
  `cryptography`.

- Monitoring, deuxième partie du lot 5 (ADR 0037 à 0039) : page « Observation » avec carte
  des composants (graphe SVG accessible, état de chaque module et flux), chronologie (canvas
  et liste virtualisée au clavier), détail d'une boucle en cascade dépliable, vues Contexte,
  Routage, Mémoire, RAG, Flux du kanban et Inter-agents, filtres communs, trace au clic, reçu
  des cartes terminées (EF-VIS-01 à 04, 06 à 10, EF-TDB-03, 04, 06) ; attribut
  `tokens_contexte` sur `boucle.tour` ; authentification de l'interface activée par défaut
  (mot de passe Argon2id, `estran interface --mot-de-passe`, sessions expirantes, délai
  croissant contre la force brute, `api.authentification`, EF-TDB-07) ; export OTLP/HTTP
  JSON des spans, coupé par défaut (`telemetrie.otlp`, EF-MON-05).
- Ressources partagées (lot 6, ADR 0040) : files dans `commun.db` (table `jeton_ressource`,
  migration commune `0008`) pour l'embedding local, le modèle local (`compatible-openai`) et
  le CPU des exécutions en bac à sable ; capacité par ressource, priorité et quota (secondes
  par heure) par agent dans `agents.yaml`, agent hors quota servi après les autres ; jetons
  d'un processus mort écartés au-delà du bail ; commande `estran agents ressources`
  (EF-AGT-04).
- Gestion des agents (lot 6, ADR 0036) : `estran agents creer | cloner | suspendre |
  reprendre | supprimer` et routes de l'API locale ; profils écrits dans
  `config/agents.d/<nom>.yaml` (fusionnés avec `agents.yaml`, relus à chaud) ; suspension
  durable par marqueur dans les données ou `suspendu: true` dans le profil ; suppression vers
  la corbeille ; clonage du profil et, sur demande, de l'index RAG ; le superviseur lance et
  arrête les agents à chaud, un par un, sans toucher aux autres (EF-AGT-05, EF-AGT-03).
- Monitoring, première partie du lot 5 (ADR 0034, 0035) : relevés de la machine toutes les
  10 s par psutil (contrat `Plateforme` 0.3.0, `mesurer_machine`, table `mesure_machine` de
  `telemetrie.db`, migration télémétrie `0002`) ; moteur d'alertes du superviseur
  (`config/alertes.yaml` relu à chaud, schéma publié, sept règles par défaut, seuils, canaux,
  rappels et plages de silence, envoi Telegram puis e-mail en secours, contrat
  `RegistreAlertes` 0.1.0, table `alerte`, migration commune `0007`, commande
  `estran alertes`) ; API `machine`, `couts`, `alertes`, `propositions` et événement SSE
  `alertes` ; interface : tableau de bord, pages Propositions, Tâches planifiées, Alertes,
  Coûts et Machine, graphiques ECharts accessibles avec tableau des données et jauges
  `<meter>` (EF-ALR-01 à 03, EF-VIS-05, EF-VIS-11, EF-TDB-01, 02, 05, EF-ACC-06, ET-UI-02,
  ET-OBS-05).
- Sous-agents et résumés du forum (lot 6, ADR 0029) : outil `sous_agent` qui confie une
  mission courte à un processus enfant éphémère (`python -m estran sous-agent`), à contexte
  neuf effacé à la fin, avec les outils du parent restreints (jamais élargis, ni
  coordination, ni mémoire, ni sous-agents), sans attente d'approbation, plafonné par la
  config et par le reste du budget de la carte du parent, à laquelle son coût est rattaché ;
  épisode structuré (résultat, décisions, actions, coût) et `Recu.sous_agents`. Résumés
  périodiques de chaque salon par le modèle du rôle `resume_forum`, réservés par un seul
  agent, écrits dans `forum/resumes/<salon>/` et indexés dans le RAG de chaque abonné ;
  commande `estran forum resumes` (EF-COO-02, EF-FOR-05, ET-BUS-08, ET-BUS-10).
- Recherche proactive en lecture seule (lot 4, étape 4.7, ADR 0033) : quand aucune carte
  n'est éligible, l'agent explore un thème de ses projets (`config/proactif.yaml`, relu à
  chaud, schéma publié) avec les seuls outils de lecture (`lecture`, `reseau`) que la
  politique lui permet ; une adresse n'est lue que si elle est déjà apparue dans la session ;
  budget quotidien dédié par agent et par projet, plafonds de `budgets.yaml`, tours et
  intervalle bornés ; arrêt dès qu'une carte devient éligible ou qu'une commande arrive ;
  rapport « Terminé » et propositions de cartes « Bloqué » (filles du rapport) à débloquer
  ou annuler ; désactivable en général, par agent et par projet. Contrat `Kanban` 0.3.0
  (`eligible`, `consigner`), nouveau contrat `SessionsProactives` 0.1.0 et module
  `proactif.sqlite`, migration `0005` de `agent.db`, commande `estran proactif`
  (EF-PRO-01 à 05).
- Multi-agents, délégation et kanban partagé (lot 6, ADR 0028) : coordinateur dans chaque
  agent, requête adressée à un agent transformée en carte de son kanban (message balisé
  comme donnée, sans effet sur les permissions), réponse renvoyée à la clôture avec le
  résultat et le coût, carte de suite chez le demandeur, refus motivés (profil, profondeur,
  boucle, budget du demandeur), échéances, profondeur de délégation plafonnée, traces dans
  la bible des deux agents, coût des cartes déléguées imputé au demandeur et visible dans
  son reçu, kanban partagé avec prise par mise à jour conditionnelle et bail. Outils
  `annuaire`, `deleguer`, `ecrire_agents`, `lire_messages`, `partager_carte`,
  `publier_forum` ; commandes `estran agents delegations | partager | partagees | retirer`
  (EF-DIR-03, 04, EF-COO-01, 03 à 05, ET-BUS-05 à 07, CU-09).
- Outils de base, MCP et bac à sable (lot 4, étape 4.5, ADR 0023 et 0024) : catalogue des
  outils (fiche complète, catégories, plateformes) déclarés par points d'entrée `outil.<nom>`
  comme les plugins ; outils de fichiers limités aux dossiers autorisés (`config/outils.yaml`),
  exécution de commandes et de code en bac à sable, recherche web (DuckDuckGo ou SearXNG) et
  lecture de pages, RAG, kanban, notification du propriétaire, messagerie inter-agents ;
  serveurs MCP (SDK officiel 2.3.0) avec liste blanche et catégories configurées ; bac à sable
  Podman ou Docker, bubblewrap, sandbox-exec, WSL2 ou mode restreint (approbation à chaque
  exécution), limites par exécution, réseau coupé ou liste blanche de domaines par mandataire
  filtrant ; contenus externes balisés ; commande `estran outils` (verifier, schema, lister,
  bac, mcp). Contrat `BacASable` 0.2.0 (EF-OUT-03 à 07, ET-SBX-01 à 04, ET-PLG-04, ET-SEC-04).

- Recette du lot 1 (étape 1.10, ADR 0032, [rapport](docs/recette/lot-1.md)) : reprise par
  injection de pannes avant et après chacun des 36 appels d'une boucle (EF-QUA-01) ; matrice
  de traçabilité EF → ET → tests générée depuis `docs/exigences/exigences.yaml`, publiée par
  la CI, avec un test qui refuse tout nouvel écart au lot 1 (ET-QUA-06) ; prototype de
  mesures de performance `evals/performance/mesurer.py` (spécifications techniques 13.3).
- Points de sauvegarde automatiques créés par le superviseur : fin de chaque carte,
  configuration rechargée, et périodiques selon `sauvegardes.intervalle_minutes`
  (EF-SAV-02, EF-MOD-08, ET-CFG-03).
- Page « Sauvegardes » de l'interface et API `GET|POST /api/sauvegardes`,
  `GET /api/sauvegardes/comparer` : lister, créer un point nommé, comparer deux points
  (EF-SAV-03, EF-SAV-04). Tests de l'interface à 320 px, avec animations réduites et sur les
  erreurs de formulaire (EF-ACC-07, 08, 09).
- Planification et déclencheurs (étape 4.6, ADR 0025 et 0026) : `config/planification.yaml`
  relu à chaud ; déclencheurs `cron` (cinq champs, fuseau nommé, changements d'heure),
  `intervalle`, `webhook` (serveur local, signature HMAC-SHA256), `fichier` (scrutation),
  `message` (Telegram, e-mail : motif sur le texte) et `manuel` ; carte créée depuis un
  modèle paramétrable, données extérieures recopiées comme données balisées ; file d'entrée
  et réservations dans `commun.db` (migration commune `0005`) : jamais deux cartes pour un
  même déclenchement, une seule carte de rattrapage après un arrêt, pas de nouvelle carte
  tant que la précédente n'est pas finie ni quand un plafond est atteint ; coût mensuel
  estimé de chaque tâche (calendrier, intervalle, fréquence déclarée ou observée × coût
  déclaré, historique ou plafond par carte) et alerte au-delà du plafond mensuel ; ordre des
  cartes par échéance à priorité égale ; message `reveiller` et battement de 5 min vers les
  agents ; `boucle.boucles_simultanees` ; contrat `RegistrePlanification` 0.1.0 ; commande
  `estran planification`, commande Telegram `/declencheurs`, routes `GET /api/planification`
  et `POST /api/planification/<nom>/declencher` (EF-PLA-01 à 05, EF-BUD-05).
- Multi-agents, bus de messages (lot 6, ADR 0027) : forum à salons et fils, canaux directs
  à plusieurs, types de messages, abonnements par salon et mot-clé filtrés par le bus,
  ordre total et livraison « au moins une fois » avec accusés, requête-réponse avec délai,
  quota horaire, taille maximale et coupure des ping-pong, épinglage et modération par le
  propriétaire, qui lit tous les canaux. Profils d'agents et salons dans
  `config/agents.yaml` (relu à chaud, schéma publié), annuaire tenu par le superviseur.
  Contrat `BusMessages` 0.2.0 et module `bus.sqlite`, migration `0004` de `commun.db`,
  commandes `estran agents` et `estran forum` (EF-AGT-01, 06, EF-FOR-01 à 04, 06,
  EF-DIR-01, 02, 05, ET-BUS-01 à 04).
- Compétences (lot 2, étape 2.6, ADR 0030) : procédures en Markdown (en-tête nom et
  description, sections Étapes, Règles, Exemples) rangées dans `commun.db`, une ligne par
  version, privées à un agent ou partagées ; descriptions ajoutées aux consignes de chaque
  boucle dans un budget de tokens, contenu chargé par l'outil `competence` et jamais
  compacté ; propositions du curateur actives seulement après accord du propriétaire, qui
  peut les corriger ; commande `estran competences`. Contrat `Competences` 0.1.0, migration
  commune `0006`, section `competences:` d'`estran.yaml` (EF-CMPT-01 à 04, EF-CMP-07).
- Mesure de la perte après compaction (lot 2, étape 2.7, ADR 0031) : jeu de scénarios
  `evals/compaction/`, rétention dans le contexte, rétention avec rappel et, avec modèles,
  perte d'exactitude des réponses ; commande `estran compaction evaluer` (EF-QUA-06, R-06).
- Interface minimale (étape 1.8, ADR 0015) : API locale FastAPI servie par le superviseur
  (`api.actif`) ou seule par `estran interface` (état, kanban, journal, commandes suspendre,
  reprendre et message, apparence, flux SSE), limitée à l'interface de bouclage avec
  contrôle de l'hôte et de l'origine ; application web React Aria (Agents, Kanban, Journal,
  Apparence) construite par Vite et pnpm ; tests Playwright et axe-core sur chaque écran et
  chaque thème, en CI. Polices embarquées OpenDyslexic et Atkinson Hyperlegible, Luciole
  prise en compte dès que ses fichiers sont déposés (ET-UI-01, ET-ACC-01, 02, 05,
  ET-SEC-06, ET-THM-06).
- Compaction du contexte (lot 2, étapes 2.1 et 2.2, ADR 0017) : mesure après chaque tour
  avec le tokenizer du modèle actif, seuil en tokens ou en pourcentage de la fenêtre (60 %
  par défaut), micro-compaction des résultats d'outils anciens et volumineux, compaction par
  le modèle du rôle `compaction` (garder, résumer, retirer), troncature de secours
  déterministe, préfixe stable jamais modifié, appels et résultats jamais séparés, N derniers
  raisonnements conservés, tout élément retiré archivé et retrouvable par l'outil `rappel`,
  événement `compaction.journal`. Contrat `Compacteur` 0.2.0, section `compaction:`
  d'`estran.yaml` (remplace `boucle.seuil_compaction_tokens`) (EF-CMP-01 à 10).
- Mémoire, bible et curateur (lot 2, étapes 2.3 à 2.5, ADR 0016) : souvenirs des étages
  projet, transprojet et archive avec confiance, usages, sources et statut ; recherche floue
  et par le sens (embedding local du RAG s'il est présent) ; fusion des doublons qui garde les
  sources ; décroissance de priorité sans suppression ; bloc projet injecté au début de chaque
  boucle dans un budget de tokens (décisions actives puis souvenirs) ; outil `rappel` ; bible
  des décisions et actions par projet, remplacement sans effacement, notes, export Markdown ;
  curateur de fin de boucle (rôle `curateur`) avec file de validation des conflits et des
  propositions peu sûres, deltas différés en cas d'échec, écritures tracées et annulables.
  Contrats `Memoire` 0.2.0, `Bible` 0.2.0, `Curateur` 0.2.0, nouveau `JournalCuration`
  0.1.0 ; modules `memoire.sqlite`, `bible.sqlite`, `curation.sqlite` ; migration `0004` de
  `agent.db` ; section `memoire:` d'`estran.yaml` ; commandes `estran memoire` et
  `estran bible` (EF-MEM, EF-BIB, EF-CUR).
- Dépôt d'état et points de sauvegarde (étape 1.7, ADR 0012) : export déterministe et
  incrémental des bases vers un dépôt Git (dulwich, sans Git installé) selon l'arborescence
  de la section 5.4, manifeste avec révisions de schéma et empreintes, objets en pointeurs
  Git LFS, scanner de secrets bloquant avant toute écriture, points étiquetés
  `sauvegarde/<date>-<nom>` avec pause des agents limitée à la copie des bases, restauration
  totale ou par agent avec contrôle d'intégrité par réexport et migrations d'un export plus
  ancien, liste des actions externes à signaler, verrou d'instance qui voyage avec l'état,
  point Git avant migration. Commandes `estran sauvegarde creer | lister | comparer |
  restaurer | verrous`. Migration `0002` de `commun.db` (EF-VER, EF-SAV, EF-MIG, ET-VER-01
  à 04, ET-SAV-01 à 05).
- Boucle agentique (étape 1.5, ADR 0008) : sept étapes avec un point de reprise chacune,
  reprise exacte après un crash, journal d'actions avec clé d'idempotence (prévue, en cours,
  faite, échouée, inconnue) sans action en double, vérification ou approbation des actions
  interrompues, messages du propriétaire lus au prochain appel, coupe-circuit sur appels
  répétés ou tours sans progrès, arrêt sur budget, validation par un modèle distinct ou par
  le propriétaire, escalade, curation en tâche de fond et reçu. Contrat `JournalBoucle`
  0.1.0 et son implémentation `journal_boucle.sqlite`, migration `0003` de `agent.db`,
  section `boucle:` d'`estran.yaml` (EF-QUA-01, ET-BCL-01, 03, 04, EF-HUM-08, 09,
  EF-KAN-08).
- Kanban (étape 1.2, ADR 0006) : machine d'états des cartes en fonctions pures (sept états,
  transitions par acteur, terminaison seulement par verdict, escalade puis blocage), graphe de
  dépendances acyclique, prise de carte par priorité avec verrou à bail et reprise après
  panne, mises à jour conditionnelles, implémentation SQLite `kanban.sqlite` du contrat
  `Kanban` 0.2.0, ordonnanceur, migration `0002` de `agent.db` (EF-KAN, ET-BUS-07).
- Événements (étape 1.4, ADR 0005) : spans au format OpenTelemetry nommés
  `<module>.<opération>`, imbriqués boucle, tour, appel ; attributs de contexte (agent,
  projet, carte, boucle, tour) et GenAI ; instrumentation automatique d'une implémentation
  de contrat, décorateur `@tracer`, `span` et `signaler` ; masquage des secrets ; puits
  SQLite à file bornée non bloquante (échantillonnage puis rejet compté), vidage par lots
  dans un fil dédié, nouvelle base `telemetrie.db` avec agrégats par minute et par jour et
  purge selon la rétention (`telemetrie:` dans `estran.yaml`). Les appels de modèles émettent
  `modeles.appel` et `modeles.generer` (ET-CTR-04, ET-OBS-01 à 03, EF-MON-01 à 04).

### Modifié

- RAG plus économe sur le Pi (ADR 0090, issue #121) : un seul modèle d'embedding par
  processus, libéré par l'API après dix minutes sans recherche, arène mémoire d'ONNX Runtime
  coupée sur le Raspberry Pi ; les recherches lisent par une seconde connexion en lecture
  seule et n'attendent plus la fin d'une indexation ; le RAG et l'embedding ont leur propre
  exécuteur au lieu du pool partagé de `asyncio.to_thread`.
- Bac à sable (issue #119) : les ports que le mandataire laisse joindre se règlent par
  `bac_a_sable.ports` dans `config/outils.yaml` (80 et 443 par défaut) ; le refus 403
  « Port non autorisé » cite les ports permis et ce réglage.
- Points de reprise (ADR 0079) : une boucle ne garde que ses deux derniers points (un seul
  une fois close), les contextes retirés quittent le magasin d'objets, et le contexte est
  compressé (zlib). Les anciens points sont élagués au démarrage de l'agent. Le disque et le
  quota Git LFS ne croissent plus avec le nombre de tours.
- Contrat `JournalBoucle` 0.2.0 : `boucles_ouvertes()`. Au démarrage, la boucle clôt avec
  leur reçu les boucles restées ouvertes alors que leur carte est terminée ou annulée.
- Le connecteur de dépôts Git du RAG lit les fichiers tels qu'ils sont dans Git
  (`core.autocrlf=false`) : même contenu indexé sur Windows que sur Linux et macOS.
- Workflow Multiplateforme : Python géré par uv imposé (`UV_PYTHON_PREFERENCE`), le Python
  préinstallé sur macOS ne chargeant pas les extensions SQLite.

### Corrigé

- Bac à sable (issue #122) : les limites POSIX (mémoire, CPU, fichiers, processus) sont
  posées par un petit lanceur Python qui se remplace ensuite par la commande (`execvp`), et
  non plus par `preexec_fn`, déconseillé dans un processus qui a des fils. Sous Windows,
  `taskkill` ne bloque plus la boucle d'événements (jusqu'à 10 s auparavant).
- Workflow « Installateurs » : la version brouillon échouait quand une seule cible était
  construite (download-artifact extrait alors l'artefact sans dossier `estran-<cible>`) ; les
  artefacts gardent maintenant leur sous-dossier de cible. Publication refusée si une seule des
  deux clés de mise à jour (variable `TAURI_UPDATER_PUBKEY`, secret `TAURI_SIGNING_PRIVATE_KEY`)
  est lisible.
- Réponses coupées par la limite de sortie (ADR 0076) : un serveur local reçoit sa
  `sortie_max` sans plafond ; une réponse tronquée est poursuivie (`boucle.continuations_max`)
  au lieu d'exécuter un appel d'outil incomplet et de tout recommencer ; arguments d'outil
  toujours envoyés sous forme d'objet (erreur 500 du gabarit Jinja de Qwen sous llama.cpp,
  refus de Gemini en repli) ; détail lisible des erreurs du fournisseur ; un morceau de
  fichier envoyé en mode « remplacer » après des écritures sur ce fichier est refusé.
- Approbations : champ « Consigne pour l'agent en cas de refus » dans l'interface ; le
  commentaire est remis au modèle avec le refus (l'API l'acceptait déjà).
- Points de sauvegarde de fin de carte bloqués avec un modèle local llama.cpp (ADR 0058) :
  ses identifiants d'appel d'outil, tirés au hasard, passaient pour des secrets. Le scanner
  ignore l'entropie des champs d'identifiant et des préfixes de fournisseur connus (les clés
  connues restent bloquées partout). Un point non créé ouvre désormais une alerte
  (`regles.sauvegarde`) et apparaît dans la page « Sauvegardes », qui permet de lever un faux
  positif par son empreinte et de réessayer.
- Application de bureau : les pages Coûts, Machine et Observation plantaient (« Cannot
  assign to read only property 'constructor' ») parce que Tauri gelait `Object.prototype`
  (`freezePrototype`), ce que les graphiques ECharts ne supportent pas. Réglage désactivé
  (ADR 0056).
- `evals/performance/mesurer.py` attendait sans fin le tableau de bord depuis l'ajout du
  mot de passe de l'interface : il désactive l'authentification de son installation de test.
- Une panne entre la conclusion de la validation et la clôture d'une boucle laissait la
  carte « Terminé » sans reçu et sa boucle ouverte pour toujours (trouvé par la recette 1.10).
- Aucun point de sauvegarde automatique n'était créé pendant le fonctionnement : la section
  `sauvegardes:` d'`estran.yaml` n'était lue par personne.

- `MessageModele` gagne `appels_outils` et `id_appel` ; l'adaptateur LiteLLM renvoie les
  appels d'outils et leurs résultats au format OpenAI.
- Contrat `PuitsEvenements` 0.2.0 : `Evenement` gagne `id_span`, un statut typé et
  `duree_ms`.

- Persistance (étape 1.1) : dossier de données unique, `commun.db` et une `agent.db` par
  agent en SQLite WAL, SQLAlchemy 2, migrations Alembic réversibles précédées d'une copie à
  chaud, identifiants ULID, magasin d'objets adressé par SHA-256, sérialisation déterministe et
  incrémentale pour l'export Git, commandes `estran donnees initialiser` et `estran donnees
  etat` (ET-DON-01 à 04).
- Licence Apache 2.0.
- Registre de modèles (étape 1.3) : `modeles.yaml` et `roles.yaml` validés ensemble, erreurs
  avec fichier et ligne en français, schémas JSON publiés, surcharges par agent ; appels avec
  réessais exponentiels et repli (ET-BCL-02) ; adaptateur LiteLLM pour Claude, Gemini, OpenAI
  et serveurs compatibles OpenAI (Ollama, vLLM) ; commandes `estran modeles verifier`,
  `lister`, `tester` et `schema`.
- Délai de carence de 7 jours sur les dépendances (`exclude-newer`), LiteLLM épinglé.
- Démarrage automatique avec la machine (EF-PLT-03, étape 1.9) : service systemd utilisateur
  avec persistance de session sous Linux et Raspberry Pi, service systemd système en option
  (Pi, VPS), LaunchAgent sous macOS, tâche planifiée à l'ouverture de session sous Windows avec
  repli sur la clé Run. Commande `estran demarrage installer|desinstaller|etat`, avec
  `--simuler` pour voir les fichiers et commandes sans rien modifier.
- Contrat `Plateforme` 0.2.0 : ajout de `desinstaller_demarrage_auto` et
  `demarrage_auto_installe`.
- Squelette du projet : paquet Python `estran` (uv, Python 3.12), 23 contrats de modules
  versionnés, configuration `estran.yaml` validée avec surcharge `ESTRAN_*`, chargeur de
  plugins par points d'entrée, plateforme par défaut, ligne de commande `estran`.
- Test d'architecture du sens des dépendances (ET-ARC-01) et tests de conformité des contrats.
- Intégration continue gratuite sur Linux x64, et matrice multiplateforme (Linux arm64,
  Windows, macOS ARM et Intel) lancée à la main.
- README, plan de développement par lots et première décision d'architecture.
- Système de thèmes accessibles (lot 5, commencé en avance) : jetons au format Design Tokens,
  validateur RGAA avec correction automatique, compilation en propriétés CSS, réglages
  d'adaptation prioritaires, suivi des préférences du système, palettes adaptées aux
  daltonismes, contraste élevé et mode sombre atténué ; thèmes Estran clair et sombre et six
  thèmes originaux d'inspiration pop culture ; commandes `estran theme` et `config/interface.yaml`.
