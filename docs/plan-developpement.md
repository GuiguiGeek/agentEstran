# Plan de développement par lots

Ce plan découpe les sept lots des spécifications fonctionnelles (section 13.1) en étapes
livrables, chacune réalisée dans une branche et une pull request. Chaque lot est utilisable
seul ; l'accessibilité et le multiplateforme s'appliquent dès le lot 1.

Principes communs à toutes les étapes :

- une étape = une pull request revue, avec la CI Linux verte ; la matrice multiplateforme
  est lancée à la main avant la fin de chaque lot ;
- chaque exigence `DOIT` traitée a au moins un test qui cite son identifiant ;
- un contrat modifié change de version, et sa suite de conformité est mise à jour ;
- toute nouvelle dépendance est ajoutée par `uv add`, donc verrouillée.

## Lot 0 : squelette (cette pull request)

- [x] Paquet `estran` (uv, Python 3.12), disposition `src/`.
- [x] 23 contrats de modules versionnés et erreurs typées (ET-CTR-01, ET-CTR-03).
- [x] Configuration `estran.yaml` validée, surcharge `ESTRAN_*`, `.env` non versionné, schéma
      JSON publié (ET-CFG-01, ET-CFG-04).
- [x] Chargeur de plugins par points d'entrée avec contrôle de version (ET-PLG-01, ET-PLG-02).
- [x] Plateforme par défaut : détection du système et dossier de données (ET-DON-01).
- [x] Test d'architecture du sens des dépendances (ET-ARC-01).
- [x] CI gratuite : lint, format, typage strict et tests sur Linux x64 à chaque push ; matrice
      Linux arm64, Windows, macOS ARM et Intel lancée à la main (ET-QUA-01, ET-QUA-02).

## Lot 1 : socle

Objectif : un agent qui traite des cartes en boucle, survit à un crash sans action en double,
et se sauvegarde dans Git. Couvre ROUT-04, ROUT-08, KAN, MOD-01 à 08, PLT, QUA-01, MON-01 à 03,
VER, SAV, ACC.

| Étape | Contenu | Exigences |
| --- | --- | --- |
| 1.1 Persistance ✓ | SQLite WAL, SQLAlchemy 2, migrations Alembic, ULID, `agent.db` et `commun.db`, stockage adressé par contenu | ET-DON-01 à 04 |
| 1.2 Kanban | Machine d'états des cartes, dépendances acycliques, verrou par mise à jour conditionnelle | KAN, ET-BUS-07 |
| 1.3 Registre de modèles | Schémas de `modeles.yaml` et `roles.yaml`, adaptateur LiteLLM, commande « tester ce modèle », réessais et repli | MOD-03, MOD-04, ROUT-04, ET-BCL-02, ET-CFG-05 |
| 1.4 Événements | Décorateur de span commun, file bornée, `telemetrie.db` | MON-01 à 03, ET-CTR-04, ET-OBS-01 à 03 |
| 1.5 Boucle et reprise ✓ | Boucle complète avec points de reprise, journal d'actions idempotent, détecteur de non-progrès | QUA-01, ET-BCL-01, 03, 04 |
| 1.6 Superviseur ✓ | Processus agents, battement, redémarrage avec délai croissant, arrêt propre, rechargement transactionnel de la config | ET-ARC-02, 03, ET-CFG-02 |
| 1.7 Dépôt d'état et sauvegardes ✓ | Export déterministe, dulwich, scanner de secrets, points de sauvegarde et restauration, verrou d'instance | VER, SAV, ET-VER-01 à 04, ET-SAV-01 à 05 |
| 1.8 Interface minimale ✓ | API FastAPI locale, SPA React Aria : kanban, état des agents, journal ; tests axe-core ([ADR 0015](adr/0015-interface-minimale.md)) | ACC, ET-UI-01, ET-ACC-01, 02 |
| 1.9 Démarrage automatique | systemd utilisateur (ou système sur Pi et VPS), LaunchAgent, tâche planifiée Windows, commande `estran demarrage` | PLT-03 |
| 1.10 Recette du lot ✓ | Test de reprise par injection de pannes, prototype de mesures de performance (section 13.3), matrice de traçabilité ; [rapport](recette/lot-1.md), [ADR 0032](adr/0032-recette-du-lot-1.md) | QUA-01, ET-QUA-06 |

## Lot 2 : contexte et mémoire

Compaction (micro puis par modèle, archive et outil de rappel), curateur de fin de boucle,
bible de projet, mémoire à quatre étages avec file de validation des conflits, compétences.
Couvre CMP, CUR, MEM, BIB, CMPT.

Étapes :

- [x] 2.1 Comptage de tokens (tokenizer du modèle actif) et micro-compaction, seuil en
      tokens ou en pourcentage de la fenêtre (EF-CMP-01 à 03, 07 ;
      [ADR 0017](adr/0017-compaction-du-contexte.md)).
- [x] 2.2 Compaction par modèle, archive et troncature de secours (EF-CMP-04 à 06, 08 à 10).
- [x] 2.3 Bible : décisions, actions consignées, remplacement sans effacement, notes, export
      Markdown, commande `estran bible` (EF-BIB-01 à 07 sauf indexation RAG ;
      [ADR 0016](adr/0016-memoire-bible-et-curateur.md)).
- [x] 2.4 Mémoire et recherche : étages projet, transprojet et archive, plein texte flou et
      sens, fusion, décroissance, injection dans un budget, outil `rappel`, commande
      `estran memoire` (EF-MEM-01 à 08).
- [x] 2.5 Curateur de fin de boucle, file de validation des conflits, deltas différés,
      écritures tracées et annulables (EF-CUR-01 à 06).
- [x] 2.6 Compétences : format Markdown, magasin partagé et versionné, descriptions dans
      les consignes, outil `competence`, validation par le propriétaire (EF-CMPT-01 à 04 ;
      [ADR 0030](adr/0030-competences.md)).
- [x] 2.7 Mesure de perte après compaction dans `evals/`, commande
      `estran compaction evaluer` ([ADR 0031](adr/0031-mesure-de-perte-apres-compaction.md)).

## Lot 3 : RAG

Connecteurs dossier et dépôt Git, puis sites web ; découpage par structure ; embedding ONNX CPU
(multilingual-e5-small int8) ; index vectoriel sqlite-vec, plein texte FTS5 trigram et
RapidFuzz, hashtags ; fusion RRF pondérée. Couvre RAG sauf e-mails.

Étapes :

- [x] 3.1 Extraction et découpage par structure, connecteurs dossier et dépôt Git
      (EF-RAG-01, 04 ; [ADR 0007](adr/0007-rag-briques.md)).
- [x] 3.2 Embedding ONNX CPU et index vectoriel sqlite-vec, commande `estran rag modele`
      (EF-RAG-05, ET-RAG-01, 02 ; [ADR 0009](adr/0009-rag-embedding-et-vectoriel.md)).
- [x] 3.3 Index plein texte flou : FTS5 trigram et RapidFuzz (EF-RAG-07).
- [x] 3.4 Étiquetage par modèle avec secours à règles, normalisation et index des hashtags
      (EF-RAG-06) ; voisins sémantiques des hashtags
      ([ADR 0014](adr/0014-rag-voisins-et-file-embedding.md)).
- [x] File d'embedding à basse priorité partagée entre agents (ET-RAG-02, ADR 0014).
- [x] 3.5 Fusion RRF pondérée, analyse de la requête et mise en forme balisée (EF-RAG-08).
- [x] Pipeline d'indexation incrémentale et de recherche, commandes `estran rag indexer`,
      `chercher` et `evaluer` (rappel@k, ET-RAG-05) ; [ADR 0010](adr/0010-rag-pipeline.md).
- [x] Extraction PDF, Office et OpenDocument ([ADR 0013](adr/0013-rag-web-et-documents.md)).
- [x] 3.6 Connecteur web : robots.txt, requêtes conditionnelles, commande
      `estran rag indexer --web` (EF-RAG-03).
- [ ] 3.7 Rappel@10 et performances sur Raspberry Pi 5 (ET-RAG-03, 05).

## Lot 4 : contrôle

Routeur par règles puis modèle de classement, escalade ; budgets ; politique d'approbation et
contrôleur indépendant ; Telegram et e-mail ; planification ; mode proactif en lecture seule ;
outils de base, MCP et bac à sable par plateforme. Couvre ROUT, BUD, HUM, PLA, PRO, OUT.

Étapes :

- [x] 4.1 Budgets de coût et de tokens par carte, jour, mois, agent et projet, alertes et
      arrêt, confirmation des cartes coûteuses ; registres partagés dans `commun.db`
      (EF-BUD-01 à 04, 06 ; [ADR 0019](adr/0019-budgets-et-registres-du-controle.md)).
- [x] 4.2 Politique d'approbation configurable, permissions d'outils, contrôleur
      indépendant, circuit d'approbation avec expiration et journal chaîné (EF-HUM-01 à 05,
      EF-OUT-01, 02, ET-SEC-05, 09 ; [ADR 0020](adr/0020-politique-et-circuit-d-approbation.md)).
- [x] 4.3 Canaux Telegram et e-mail de secours, commandes du propriétaire, commande
      `estran controle` (EF-HUM-06 à 08, 10, ET-SEC-08 ;
      [ADR 0021](adr/0021-canaux-et-centre-de-controle.md)).
- [x] 4.4 Routeur par règles puis modèle de classement, forçage, escalade sur erreurs
      d'outil répétées, choix du modèle selon la fenêtre (EF-ROUT-01 à 09 ;
      [ADR 0022](adr/0022-routeur.md)). Restent : noms et nombre de niveaux paramétrables
      (EF-ROUT-01), suggestions de règles d'après l'historique (EF-ROUT-10).
- [x] 4.5 Outils de base, serveurs MCP avec liste blanche et bac à sable par plateforme
      (conteneur, bubblewrap, sandbox-exec, WSL2, mode restreint), commande `estran outils`
      (EF-OUT-03 à 07, ET-SBX-01 à 04, ET-PLG-04 ; [ADR 0023](adr/0023-outils-de-base-catalogue-et-mcp.md),
      [ADR 0024](adr/0024-bac-a-sable-par-plateforme.md)). Reste : essais réels macOS, Windows et
      Podman.
- [x] 4.6 Planification et déclencheurs (cron, intervalle, webhook, fichier, message,
      manuel), file d'entrée, ordonnanceur par échéance, réveil périodique, boucles
      simultanées, coût mensuel estimé (EF-PLA-01 à 05, EF-BUD-05 ;
      [ADR 0025](adr/0025-planification-et-declencheurs.md),
      [ADR 0026](adr/0026-cron-et-cout-mensuel.md)).
- [x] 4.7 Mode proactif en lecture seule : thèmes par projet, outils de lecture seuls, liens
      connus seulement, budget quotidien dédié, arrêt dès qu'une carte est éligible, rapport
      « Terminé » et propositions « Bloqué » à valider, désactivable par agent et par projet,
      commande `estran proactif` (EF-PRO-01 à 05 ;
      [ADR 0033](adr/0033-recherche-proactive.md)). Reste : vue des propositions dans
      l'interface (lot 5).

## Lot 5 : interface et monitoring

Vues graphiques (ECharts accessibles, carte des composants, chronologie), alertes, application
Tauri, installateurs natifs signés, assistant de premier lancement, système de thèmes et
réglages d'adaptation, migration entre machines. Couvre VIS, TDB, ALR, INS, GUI, THM, MIG.

Commencé en avance, car indépendant des lots 2 à 4 :

- [x] 5.0 Moteur de thèmes : jetons DTCG, validateur RGAA avec correction automatique,
      compilateur CSS, réglages d'adaptation et préférences du système, palettes daltonisme,
      deux thèmes de base et six thèmes pop culture originaux, galerie d'aperçu
      (EF-THM-01, 03 à 10, 12 ; ET-THM-01 à 05, 07, 08 ; [ADR 0004](adr/0004-systeme-de-themes.md)).
- [x] Polices OpenDyslexic et Atkinson Hyperlegible embarquées (ET-THM-06), avec l'interface de
      l'étape 1.8 ; Luciole prise en compte dès que ses fichiers sont déposés (ADR 0015).
- [ ] Éditeur de thème avec aperçu en direct, import et export (EF-THM-02).

Monitoring, en deux pull requests :

- [x] 5.1 Relevés de la machine, alertes et premières vues : moteur d'alertes paramétrable
      (EF-ALR-01 à 03), vues Coûts et Machine (EF-VIS-05, 11), tableau de bord (EF-TDB-01,
      02, 05), pages Propositions (suite de 4.7) et Tâches planifiées (suite de 4.6),
      graphiques ECharts accessibles (ET-UI-02, EF-ACC-06) ([ADR 0034](adr/0034-monitoring-releves-et-vues.md),
      [ADR 0035](adr/0035-alertes.md)).
- [x] 5.2 Carte des composants, chronologie et détail de boucle, vues Contexte, Routage,
      Mémoire, RAG, Kanban et Inter-agents, filtres communs et trace au clic, reçus des
      cartes, authentification (EF-VIS-01 à 04, 06 à 10, EF-TDB-03, 04, 06, 07), export
      OTLP (EF-MON-05) ([ADR 0037](adr/0037-vues-detaillees-du-monitoring.md),
      [ADR 0038](adr/0038-authentification-de-l-interface.md),
      [ADR 0039](adr/0039-export-otlp.md)). Reportés : clés d'accès WebAuthn, flux cumulé
      par état du kanban (historique des transitions).
- [x] 5.3 Migration entre machines : coffre des secrets (trousseau, repli fichier), envoi du
      dépôt d'état vers GitHub privé ou un dossier avec miroir chiffré et LFS, fréquence
      d'envoi depuis l'interface (EF-VER-06, 07 ; ET-SEC-01, ET-VER-05, 06), récupération,
      analyse, import avec secrets, chemins réassociés et contrôle d'intégrité, verrous
      d'instance pris au lancement, export `.zip`, sources RAG déclarées et reconstruction
      des index (EF-MIG-01 à 05, ET-SAV-05) ([ADR 0041](adr/0041-coffre-et-depot-distant.md),
      [ADR 0042](adr/0042-migration-entre-machines.md)).
- [x] 5.4 Assistant de premier lancement web, y compris « Restaurer depuis un dépôt » et
      installation sans écran par code à usage unique, vérifications immédiates et reprise
      des étapes passées (EF-INS-03 à 06, 09, EF-THM-11, ET-PLT-06 ;
      [ADR 0043](adr/0043-assistant-de-premier-lancement.md)).
- [x] 5.5 Application de bureau Tauri (fenêtre, barre système, cœur gelé en processus compagnon
      surveillé), installateurs NSIS, DMG, AppImage, .deb, .rpm et .deb arm64 par workflow
      manuel, signatures minisign et empreintes, mises à jour avec point de sauvegarde et
      retour arrière, désinstallation qui conserve ou exporte les données (EF-GUI-01,
      EF-INS-01, 02, 07, 08, ET-PLT-01, 02, 05, ET-ACC-06 ;
      [ADR 0044](adr/0044-application-de-bureau.md),
      [ADR 0045](adr/0045-installateurs-et-mises-a-jour.md)). Sans certificat payant : pas
      de notarisation macOS ni de signature Authenticode.
- [ ] Réglages d'adaptation au premier écran de l'installateur (EF-THM-11).

## Lot 6 : multi-agents

Profils d'agents, annuaire, broker de messages (forum et canaux directs), kanban partagé,
délégation et sous-agents. Couvre AGT, FOR, DIR, COO.

- [x] Bus de messages sur `commun.db`, profils, salons et annuaire ([ADR 0027](adr/0027-bus-de-messages-et-annuaire.md)).
- [x] Délégation, kanban partagé et imputation des coûts au demandeur ([ADR 0028](adr/0028-delegation-et-kanban-partage.md)).
- [x] Sous-agents à contexte neuf et résumés du forum indexés pour les abonnés
      (EF-COO-02, EF-FOR-05 ; [ADR 0029](adr/0029-sous-agents-et-resumes-du-forum.md)).
- [x] Créer, cloner, suspendre et supprimer un agent (EF-AGT-05 ;
      [ADR 0036](adr/0036-gestion-des-agents.md)). Écrans du tableau de bord avec le lot 5.
- [x] Files partagées avec priorité et quota par agent (EF-AGT-04 ;
      [ADR 0040](adr/0040-files-des-ressources-partagees.md)).

## Lot 7 : consolidation

Connecteur e-mail (IMAP en lecture seule) pour le RAG, jeu de tâches de référence complet,
audit RGAA complet, endurance 72 h et tests de charge sur Raspberry Pi. Couvre RAG-02, QUA-06,
ACC-10, QUA-02. Rapport : [recette du lot 7](recette/lot-7.md).

- [x] Recette étendue à tous les lots, exigences DOIT sans test fermées ou rattachées à une
      pull request du lot ; niveaux de routage paramétrables (EF-ROUT-01) ; EF-PLT-02 fermé
      ([ADR 0046](adr/0046-niveaux-parametrables-et-recette-complete.md)).
- [x] RAG : connecteur e-mail IMAP, surveillance des sources, retrait d'une source,
      réindexation au changement d'embedding, requête d'essai, citations (RAG-02, 03, 09,
      10, 12, 13 ; [ADR 0047](adr/0047-rag-email-surveillance-et-reindexation.md)).
- [x] Interface : approbations et actions fréquentes sur l'accueil, bible consultable,
      confirmations nommées, système de composants vérifié, flux cumulé du kanban par état,
      mémoire, sources et compétences partagées (GUI-04 à 06, QUA-03 ;
      [ADR 0048](adr/0048-interface-de-consolidation.md)).
- [x] Interface : configuration par formulaires, validation en direct et aide contextuelle
      (GUI-03 ; [ADR 0049](adr/0049-configuration-par-formulaires.md)).
- [x] Clés d'accès WebAuthn (ET-SEC-07 ; [ADR 0050](adr/0050-cles-d-acces-webauthn.md)).
- [x] Jeu de tâches de référence, audit RGAA et déclaration d'accessibilité, outils
      d'endurance et de charge (QUA-06, ACC-10, QUA-02 ;
      [ADR 0051](adr/0051-qualite-mesuree-accessibilite-et-endurance.md)). Passage de 72 h,
      mesures du Raspberry Pi et contrôle aux lecteurs d'écran : chez le propriétaire.

## Décisions prises avant le lot 1

- Licence du projet : Apache 2.0 (8 décembre 2026).
- Protection de la branche `main` (ET-QUA-02) : non activée tant que le dépôt est privé, car
  elle y est payante. Chaque étape passe par une pull request avec la CI verte, fusionnée
  seulement avec l'accord du propriétaire. À activer gratuitement si le dépôt devient public.
- Développement sans aucun surcoût (décidé le 8 décembre 2026) : la CI automatique se limite
  à Linux x64 et ne doit pas dépasser le quota gratuit. Si le dépôt devient public, toutes les
  plateformes deviennent gratuites et peuvent repasser en automatique.
