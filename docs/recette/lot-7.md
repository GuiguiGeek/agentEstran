# Recette du lot 7 : consolidation

Le lot 7 ferme les exigences restées sans test et ajoute ce que le plan lui réserve :
connecteur e-mail du RAG (EF-RAG-02), jeu de tâches de référence complet (EF-QUA-06), audit
RGAA (EF-ACC-10), outils d'endurance et de charge pour le Raspberry Pi (EF-QUA-02). Il est
livré en plusieurs pull requests ; ce rapport est tenu à jour par chacune.

## Matrice de traçabilité

`tests/recette/test_tracabilite.py` contrôle désormais tous les lots (ADR 0046) : toute
exigence DOIT a un test qui la cite ou un scénario documenté, sauf les écarts de `ECARTS`.

Au début du lot : 27 exigences DOIT sans test. Après la première pull request : 11 ; après
la deuxième (RAG) : 5 ; après la troisième (interface) : 1 ; après la quatrième
(configuration par formulaires) : aucune.

Plus aucun écart admis : `ECARTS` est vide.

## Fermés par la première pull request

- EF-ROUT-01 : niveaux paramétrables en nombre et en nom (ADR 0046).
- EF-PLT-02 : un outil d'une autre plateforme est signalé, désactivé, et n'empêche rien.
- EF-ROUT-06, EF-BIB-01, EF-CUR-01, EF-CUR-02, EF-CMP-01, EF-CMP-05, EF-CMP-06, EF-RAG-05,
  EF-MON-04, EF-MOD-09 : déjà tenues, désormais vérifiées par un test qui les cite.
- EF-QUA-04 : accès réseau recensés module par module, envois facultatifs coupés par défaut.
- EF-QUA-05 : français par défaut (configuration, interface, notifications, bible).
- EF-TDB-02 : une carte créée hors de l'interface apparaît en moins de 2 s (Playwright).
- EF-TDB-08 : interface en français, thèmes clair et sombre (Playwright).

## Fermés par la deuxième pull request (RAG, ADR 0047)

- EF-RAG-02 : connecteur e-mail IMAP en lecture seule (`estran rag indexer --email`).
- EF-RAG-03 : surveillance des sources par l'agent : fichiers et dépôts toutes les
  5 minutes, e-mail toutes les heures, sites web chaque jour.
- EF-RAG-09 : chaque extrait porte sa date d'indexation, et l'outil demande au modèle de
  citer ses sources.
- EF-RAG-10 : `estran rag retirer <source>` retire toutes les portions d'une source.
- EF-RAG-12 : formulaire « Tester une requête » dans la vue RAG du tableau de bord.
- EF-RAG-13 : un nouveau modèle d'embedding est revectorisé en tâche de fond, l'ancien index
  servant jusqu'à la bascule.

## Fermés par la troisième pull request (interface, ADR 0048)

- EF-QUA-03 : page « Bible des projets » : décisions, actions et notes de chaque agent, par
  projet, nature ou recherche, avec le reçu de la carte d'origine.
- EF-GUI-04 : l'accueil montre les demandes d'approbation (approuver ou refuser en un clic),
  un bouton « Nouvelle tâche » par agent (deux clics) et « Suspendre » (un clic).
- EF-GUI-05 : supprimer un agent, un souvenir ou une source passe par une fenêtre qui nomme
  ce qui sera supprimé, le focus sur « Garder ».
- EF-GUI-06 : `tests/conformite/test_systeme_composants.py` vérifie que couleurs, polices et
  espacements viennent des jetons du thème, que chaque thème livré définit tous les jetons
  utilisés, et que boutons et champs viennent d'un seul jeu de composants.
- Ajouts reportés du lot 5 : flux cumulé par état du kanban (historique `transition_carte`,
  migration agent 0006) et page « Connaissances » (mémoire, sources du RAG, compétences
  partagées dans l'annuaire et propres à chaque agent).

## Fermé par la quatrième pull request (configuration, ADR 0049)

- EF-GUI-03 : pages « Configuration : … » pour agents, registre de modèles, rôles, routage,
  budgets, règles d'approbation, outils, sources, installation et canaux, alertes, tâches
  planifiées et recherche proactive. Le formulaire est dessiné par le schéma du modèle,
  validé en direct par le modèle lui-même (erreur sous le champ), avec l'aide tirée des
  commentaires du fichier ou du code ; l'enregistrement garde les commentaires et la
  version précédente.

## Ajouté avec la quatrième pull request (ADR 0050)

- ET-SEC-07 : clés d'accès WebAuthn (inscription, connexion, retrait), vérifiées par un
  authentificateur logiciel et l'authentificateur virtuel de Chromium. À ouvrir à
  `http://localhost:<port>/` : les navigateurs refusent les clés sur une adresse IP.

## Ajouté par la cinquième pull request (ADR 0051)

- Scénario EF-QUA-06 : `estran taches evaluer evals/taches/taches-estran.yaml` rejoue neuf
  tâches de référence (corriger un fichier, répondre à une question, résumer, inventorier,
  relever des TODO, renommer une fonction, convertir un CSV, découper en sous-tâches, plan
  de migration) avec l'agent complet. En simulé, dans la CI : 9 sur 9 réussies, les trois
  niveaux du routeur couverts. Avec `--reel --reference <rapport.json>` : comparaison de
  la qualité, du coût et de la latence à un passage précédent, et de l'empreinte
  (configuration des modèles, consignes, code).
- EF-ACC-10 : audit RGAA 4.1.2 de l'interface, [grille](../accessibilite/grille-rgaa-4.1.2.yaml)
  et [déclaration d'accessibilité](../accessibilite/declaration-accessibilite.md), aussi
  affichée dans l'interface. 62 critères conformes, aucun non conforme, 33 non
  applicables, 11 à vérifier au lecteur d'écran. Cinq défauts trouvés et corrigés : plan du
  site (12.1, 12.3, 12.4), infobulles des graphiques (10.13), groupes de la configuration
  (11.5, 11.6), finalité des champs (11.13), titre d'un tableau (5.4).
- EF-QUA-02 : `evals/endurance/endurance.py` (endurance et charge d'un vrai superviseur,
  modèles simulés ou réels, crashs provoqués). Sur un PC x86 : environ 860 Mo pour le
  superviseur et 2 agents au travail, 40 cartes par minute, chaque agent tué relancé,
  aucune action en double.
- Défaut trouvé par l'endurance et corrigé : les clés d'idempotence des actions étaient
  prises pour des secrets, et aucun point de sauvegarde automatique n'était créé dès qu'un
  agent avait agi.

## Ce qui demande le matériel ou les comptes du propriétaire

Rien de ceci n'est simulé ni déclaré réussi par la recette : ; chaque essai est déroulé pas à pas dans le
[guide de recette matériel](guide-materiel.md), résultats dans la
[fiche](resultats-materiel.md).

- **Raspberry Pi 5** : performances (`evals/performance/mesurer.py`), RAM sous 1 Go pour
  2 agents (EF-QUA-02, `evals/endurance/endurance.py charge`), Raspberry Pi OS 64 bits,
  rappel@10 et latence du RAG (ET-RAG-03, 05).
- **Endurance de 72 h** avec un vrai modèle : `evals/endurance/endurance.py endurance
  --duree 72h --crash 6h --reel` (compaction, crash provoqué, reprise sans action en double).
- **Lecteurs d'écran** (NVDA, JAWS, VoiceOver, Orca) : les 11 critères RGAA « à vérifier »
  de la grille.
- **Clés WebAuthn** réelles (clé de sécurité, empreinte, téléphone).
- **Clé d'un fournisseur de modèles** pour le jeu de tâches de référence rejoué en vrai
  (`estran taches evaluer … --reel --sortie reference.json`).
- **Boîte e-mail** IMAP pour un essai réel du connecteur.
