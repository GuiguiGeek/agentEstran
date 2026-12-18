# Décisions d'architecture

Une décision par fichier, numérotée (`NNNN-titre.md`), avec contexte, décision et
conséquences (ET-QUA-04). Une décision remplacée n'est pas supprimée : son statut indique
celle qui la remplace.

| N° | Décision | Statut |
| --- | --- | --- |
| [0001](0001-structure-du-depot-et-socle.md) | Structure du dépôt et socle Python | proposée |
| [0002](0002-persistance.md) | Persistance : SQLite, migrations, magasin d'objets | proposée |
| [0003](0003-registre-de-modeles-et-litellm.md) | Registre de modèles, réessais et LiteLLM | proposée |
| [0004](0004-systeme-de-themes.md) | Système de thèmes accessibles | proposée |
| [0005](0005-evenements-et-telemetrie.md) | Événements, spans et telemetrie.db | proposée |
| [0006](0006-kanban.md) | Kanban : machine d'états, dépendances et verrous à bail | proposée |
| [0007](0007-rag-briques.md) | RAG : découpage, plein texte flou, hashtags et fusion | proposée |
| [0008](0008-boucle-agentique.md) | Boucle agentique, points de reprise et journal d'actions | proposée |
| [0009](0009-rag-embedding-et-vectoriel.md) | RAG : embedding local sur CPU et index vectoriel sqlite-vec | proposée |
| [0010](0010-rag-pipeline.md) | RAG : pipeline d'indexation et de recherche | proposée |
| [0011](0011-superviseur.md) | Superviseur, processus d'agents et liaison par flux standard | proposée |
| [0012](0012-depot-d-etat-et-sauvegardes.md) | Dépôt d'état Git et points de sauvegarde | proposée |
| [0013](0013-rag-web-et-documents.md) | RAG : connecteur web, PDF, Office et OpenDocument | proposée |
| [0014](0014-rag-voisins-et-file-embedding.md) | RAG : voisins sémantiques des hashtags et file d'embedding partagée | proposée |
| [0015](0015-interface-minimale.md) | Interface minimale, API locale et polices de lisibilité | proposée |
| [0016](0016-memoire-bible-et-curateur.md) | Mémoire, bible de projet et curateur de fin de boucle | proposée |
| [0017](0017-compaction-du-contexte.md) | Compaction du contexte de travail | proposée |
| [0019](0019-budgets-et-registres-du-controle.md) | Budgets et registres partagés du contrôle | proposée |
| [0020](0020-politique-et-circuit-d-approbation.md) | Politique d'approbation, permissions d'outils et circuit d'approbation | proposée |
| [0021](0021-canaux-et-centre-de-controle.md) | Canaux Telegram et e-mail, centre de contrôle du propriétaire | proposée |
| [0022](0022-routeur.md) | Routeur de complexité : règles, classement par modèle, escalade | proposée |
| [0023](0023-outils-de-base-catalogue-et-mcp.md) | Outils de base, catalogue et serveurs MCP | proposée |
| [0024](0024-bac-a-sable-par-plateforme.md) | Bac à sable par plateforme | proposée |
| [0025](0025-planification-et-declencheurs.md) | Planification : déclencheurs, file d'entrée et réservations | proposée |
| [0026](0026-cron-et-cout-mensuel.md) | Expressions cron sans dépendance et coût mensuel estimé | proposée |
| [0027](0027-bus-de-messages-et-annuaire.md) | Bus de messages, profils et annuaire des agents | proposée |
| [0028](0028-delegation-et-kanban-partage.md) | Délégation entre agents, kanban partagé et imputation des coûts | proposée |
| [0029](0029-sous-agents-et-resumes-du-forum.md) | Sous-agents à contexte neuf et résumés du forum | proposée |
| [0030](0030-competences.md) | Compétences | proposée |
| [0031](0031-mesure-de-perte-apres-compaction.md) | Mesure de la perte après compaction | proposée |
| [0032](0032-recette-du-lot-1.md) | Corrections de la recette du lot 1 : points automatiques, boucles orphelines | proposée |
| [0033](0033-recherche-proactive.md) | Recherche proactive en lecture seule | proposée |
| [0034](0034-monitoring-releves-et-vues.md) | Monitoring : relevés de la machine et vues graphiques | proposée |
| [0035](0035-alertes.md) | Alertes du superviseur | proposée |
| [0036](0036-gestion-des-agents.md) | Créer, cloner, suspendre et supprimer des agents | proposée |
| [0037](0037-vues-detaillees-du-monitoring.md) | Vues détaillées du monitoring | proposée |
| [0038](0038-authentification-de-l-interface.md) | Authentification de l'interface | proposée |
| [0039](0039-export-otlp.md) | Export OTLP vers un outil d'observabilité externe | proposée |
| [0040](0040-files-des-ressources-partagees.md) | Files des ressources partagées, avec priorité et quota par agent | proposée |
| [0043](0043-assistant-de-premier-lancement.md) | Assistant de premier lancement, sur l'écran ou depuis le réseau | proposée |
| [0044](0044-application-de-bureau.md) | Application de bureau Tauri et cœur Python en processus compagnon | proposée |
| [0045](0045-installateurs-et-mises-a-jour.md) | Installateurs natifs, signatures, mises à jour et désinstallation | proposée |
| [0041](0041-coffre-et-depot-distant.md) | Coffre des secrets, dépôt distant et miroir chiffré | proposée |
| [0042](0042-migration-entre-machines.md) | Migration entre machines et verrous d'instance au lancement | proposée |
| [0046](0046-niveaux-parametrables-et-recette-complete.md) | Niveaux de routage paramétrables et recette étendue à tous les lots | proposée |
| [0047](0047-rag-email-surveillance-et-reindexation.md) | E-mail, surveillance des sources et réindexation du RAG | proposée |
| [0048](0048-interface-de-consolidation.md) | Approbations, bible, connaissances et système de composants dans l'interface | proposée |
| [0049](0049-configuration-par-formulaires.md) | Configuration par formulaires | proposée |
| [0050](0050-cles-d-acces-webauthn.md) | Clés d'accès WebAuthn | proposée |
| [0051](0051-qualite-mesuree-accessibilite-et-endurance.md) | Jeu de tâches de référence, audit RGAA et outils d'endurance | proposée |
| [0052](0052-passerelle-des-modeles-et-agents-allages.md) | Passerelle des modèles partagée et processus d'agents allégés | proposée |
| [0053](0053-robustesse-de-l-interface-sous-windows.md) | Robustesse de l'interface et des appels sortants sous Windows | proposée |
| [0054](0054-journaux-de-debogage.md) | Journaux de débogage, niveaux réglables et page « Débogage » | proposée |
| [0055](0055-modeles-locaux-proposes-selon-la-machine.md) | Modèles locaux proposés selon la machine | proposée |
| [0056](0056-prototype-non-gele-dans-la-fenetre-de-bureau.md) | Prototype d'objet non gelé dans la fenêtre de bureau | proposée |
| [0057](0057-livrable-visible-et-boucle-qui-aboutit.md) | Livrable visible et boucle qui aboutit avec un petit modèle | proposée |
| [0058](0058-faux-positifs-du-scanner-et-echecs-de-sauvegarde-visibles.md) | Faux positifs du scanner de secrets et échecs de sauvegarde visibles | proposée |
| [0059](0059-demandes-en-langage-courant-et-repartiteur.md) | Demandes en langage courant et répartiteur | proposée |
| [0060](0060-detail-d-une-carte.md) | Détail d'une carte : tout ce qu'elle a produit | proposée |
| [0063](0063-formulaires-essentiel-d-abord.md) | Formulaires de configuration : l'essentiel d'abord | proposée |
| [0064](0064-navigation-usage-courant-et-parametres.md) | Navigation : l'usage courant d'abord, « Paramètres et technique » à part | proposée |
| [0070](0070-outils-git-et-demandes-de-fusion.md) | Outils git et demandes de fusion sur un dépôt déclaré | proposée |
| [0071](0071-taches-confiees-par-issues-github.md) | Tâches confiées par des issues GitHub | proposée |
| [0072](0072-taches-planifiees-en-clair.md) | Tâches planifiées en clair, créées et modifiées depuis l'interface | proposée |
| [0073](0073-tout-faire-par-une-demande.md) | Tout faire par une demande en langage courant | proposée |
| [0074](0074-dialogue-vocal.md) | Dialogue vocal, dictée locale et lecture par les voix du système | proposée |
| [0075](0075-consignes-selon-le-modele.md) | Consignes et limites selon le modèle | proposée |
| [0076](0076-reponses-coupees-par-la-limite-de-sortie.md) | Réponses coupées par la limite de sortie | proposée |
| [0077](0077-emplacement-des-donnees-au-choix.md) | Emplacement des données au choix, et leur déplacement | proposée |
| [0078](0078-accueil-conversationnel.md) | Accueil conversationnel : demandes et réponses dans un même fil | proposée |
| [0079](0079-retention-des-points-de-reprise.md) | Rétention et compression des points de reprise | proposée |
| [0080](0080-dette-technique-du-15-decembre.md) | Cookies `Secure` en HTTPS, relève GitHub tolérante aux limites, socle des magasins SQLite | proposée |
| [0081](0081-icones-marines.md) | Icônes marines de l'interface | proposée |
| [0082](0082-interface-adaptative-et-menu-reductible.md) | Interface adaptative (téléphone, tablette, bureau) et menu réductible | proposée |
| [0083](0083-equipage-et-kanban-de-tous-les-agents.md) | Équipage dans la barre latérale et kanban de tous les agents | proposée |
| [0084](0084-liens-vers-les-fichiers-produits.md) | Liens vers les fichiers produits : aperçu, ouverture, dossier, téléchargement | proposée |
| [0085](0085-carte-kanban-simplifiee.md) | Carte du kanban simplifiée : titre, ce qui se passe, menu d’actions | proposée |
| [0086](0086-compaction-en-rafale.md) | Compaction en rafale, doubles lectures et requête de compaction bornée | proposée |
| [0087](0087-plan-et-memo-hors-historique.md) | Plan coché et mémo hors historique, affichés en direct | proposée |
| [0088](0088-lecons-sans-decroissance.md) | Leçons opérationnelles sans décroissance, sous un plafond du budget d'injection | proposée |
| [0089](0089-categories-d-engagement-du-controleur.md) | Catégories d’engagement du contrôleur indépendant | proposée |
| [0090](0090-rag-econome-sur-le-pi.md) | RAG économe sur le Pi : un embedding par processus, lecteur séparé, exécuteur dédié | proposée |
| [0091](0091-tiroirs-d-outils.md) | Tiroirs d’outils ouverts à la demande | proposée |
| [0092](0092-interpellation-non-bloquante.md) | Interpellation non bloquante du propriétaire | proposée |
| [0093](0093-epopees-a-statut-calcule.md) | Épopées du kanban à statut et avancement calculés | proposée |
| [0094](0094-sous-agents-sur-arbres-git-ephemeres.md) | Sous-agents sur arbres git éphémères et intégration contrôlée | proposée |
| [0095](0095-preuves-des-souvenirs.md) | Preuves des souvenirs attribués au propriétaire : citations vérifiées | proposée |
| [0096](0096-api-a-jeton-pour-les-programmes-clients.md) | API à jeton pour les programmes clients : créer et suivre des cartes | proposée |
| [0097](0097-acces-telephone-tailscale-et-application-installable.md) | Accès depuis le téléphone par Tailscale et application installable | proposée |
