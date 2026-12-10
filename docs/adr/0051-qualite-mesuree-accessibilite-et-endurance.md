# ADR 0051 : qualité mesurée, audit RGAA et outils d'endurance

- Statut : proposée
- Date : 2026-12-10

## Contexte

Le lot 7 doit livrer trois choses que les lots précédents ont préparées sans les finir :

- EF-QUA-06 : un jeu de tâches de référence rejoué à chaque changement de modèle, de
  consignes ou de module, qui compare qualité, coût et latence. Il n'existait que des
  évaluations de modules (rappel@10 du RAG, perte après compaction) ;
- EF-ACC-10 et ET-ACC-04 : un audit RGAA complet et une déclaration d'accessibilité. Les
  tests axe-core couvraient la part automatique ;
- EF-QUA-02 et la recette du Raspberry Pi : des outils d'endurance (72 h) et de charge à
  lancer sur le matériel du propriétaire.

Contraintes : tout reste gratuit (CI comprise), aucune dépendance de plus, et rien de ce qui
demande du matériel ou un compte n'est simulé puis déclaré réussi.

## Décision

1. **Jeu de tâches de référence** (`modules/evaluation/taches.py`,
   `evals/taches/taches-estran.yaml`, `estran taches evaluer`). Chaque tâche est une carte
   avec ses fichiers de départ et des vérifications objectives (contenu d'un fichier,
   réponse finale, cartes créées). Elle tourne dans une installation neuve, avec l'agent
   assemblé comme en production : routage, politique et contrôleur, validation, curation,
   budgets. `assembler()` accepte pour cela une fabrique de fournisseurs.
   - **Mode simulé**, gratuit et lancé par la CI : un fournisseur rejoue le script de
     l'exécutant et répond aux rôles annexes, reconnus à leurs consignes. Les tokens sont
     estimés et le coût calculé aux prix du registre : une consigne qui grossit ou un module
     qui casse une étape se voit sans clé.
   - **Mode réel** (`--reel`) : les modèles configurés, à lancer par le propriétaire à
     chaque changement de modèle ou de consignes.
   - Une validation humaine demandée par un niveau (expert) est accordée d'office et
     comptée : on mesure le travail de l'agent.
   - Le rapport JSON porte une **empreinte** (configuration des modèles, consignes, code) ;
     `--reference` dit ce qui a changé et signale les régressions au-delà des tolérances du
     jeu (qualité, coût +25 %, latence +50 % et plus d'une seconde).
2. **Audit RGAA 4.1.2** (`docs/accessibilite/`). Une grille YAML des 106 critères donne
   pour chacun un statut (conforme, non conforme, non applicable, à vérifier), le constat
   et les tests qui le prouvent. `tests/conformite/test_rgaa.py` vérifie que la grille est
   complète, que chaque preuve citée existe, que la déclaration et la page « Accessibilité »
   reprennent ses chiffres, et garde les constats qu'un contrôle statique peut tenir
   (tableaux titrés, pas de cadre ni de média, liens vers un nouvel onglet annoncés, pas de
   raccourci d'une touche). Les critères qui demandent un lecteur d'écran restent « à
   vérifier » : aucune mention « partiellement » ou « totalement conforme » n'est
   revendiquée tant qu'il en reste.
3. **Défauts corrigés pendant l'audit** : plan du site lié depuis le pied de chaque page
   (12.1, 12.3, 12.4), page « Déclaration d'accessibilité », infobulles des graphiques
   masquables par Échap et survolables (10.13), sections de la configuration en groupes
   nommés (11.5, 11.6), finalité de l'identifiant et de l'adresse e-mail (11.13), titre du
   tableau de la chronologie (5.4). Nouveaux tests de bout en bout : espacement du texte
   redéfini (10.12), plan du site, infobulles, finalité des champs.
4. **Endurance et charge** (`evals/endurance/endurance.py`). Un vrai superviseur et ses
   agents tournent dans une installation neuve ; les modèles sont simulés par un petit
   serveur compatible OpenAI lancé par l'outil (toute la pile, LiteLLM compris, est
   exercée), ou réels avec `--reel`. L'outil donne une carte par agent à chaque cadence (ou
   un lot d'un coup en mode charge), tue un agent au hasard si on le demande, relève la
   mémoire, le processeur, les descripteurs, le disque et le temps de réponse de l'API, et
   juge : RAM sous 1 Go pour 2 agents, pente de mémoire sous 5 Mo/h après échauffement,
   chaque agent tué relancé, aucune action en double (une seule sous-carte par carte),
   aucune carte bloquée, aucun point de sauvegarde manqué. La CI lance un passage de
   20 secondes avec un crash, pour vérifier l'outil ; le passage de 72 h et le Pi restent
   chez le propriétaire.

## Conséquences

- Premier passage de l'outil d'endurance : il a trouvé un défaut réel. Les clés
  d'idempotence des actions (ULID, rang, empreinte hexadécimale) étaient prises pour des
  secrets par le scanner de l'export, et **aucun point de sauvegarde automatique n'était
  créé** dès qu'un agent avait agi. Le scanner reconnaît désormais ces identifiants.
- Mesure sur un PC x86 (modèles simulés) : 2 agents et le superviseur tiennent environ
  860 Mo au travail, dont près de 350 Mo par agent une fois LiteLLM chargé (40 Mo au
  repos). C'est sous la cible de 1 Go du Pi mais avec peu de marge : à mesurer sur le Pi.
- Charge sur le même PC : 40 cartes par minute avec 2 agents et un modèle répondant en
  50 ms ; l'API répond en moins de 15 ms au 95e centile pendant la charge.
- Le jeu de référence ajoute environ 10 secondes à la CI, l'endurance courte environ 50.
