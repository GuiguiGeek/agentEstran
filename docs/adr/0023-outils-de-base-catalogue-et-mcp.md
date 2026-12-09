# ADR 0023 : outils de base, catalogue et serveurs MCP

- Statut : proposée
- Date : 2026-12-09

## Contexte

Le lot 4 doit livrer les outils de base de la v1 (EF-OUT-03), le chargement d'outils depuis
des serveurs MCP avec liste blanche (EF-OUT-04, ET-PLG-04), la troncature des résultats trop
longs avec archive complète (EF-OUT-06) et l'ajout d'un outil par plugin sans toucher au cœur
(EF-OUT-07). L'ADR 0020 fixe ce qu'un outil déclare (`categories`) et comment la politique
filtre et soumet ses appels. Tout doit rester gratuit et multiplateforme.

## Décision

1. **Catalogue** (`core/outils.py`, `CatalogueOutils`) : chaque outil rend une fiche complète
   (nom compatible avec les fournisseurs, description, schéma JSON d'objet, catégories de
   l'ADR 0020, plateformes ou `*`). Une fiche incomplète, un nom déjà pris ou une version de
   contrat incompatible sont refusés et visibles dans `estran outils lister` ; un outil d'une
   autre plateforme n'est pas présenté au modèle.
2. **Plugins** : un outil est un point d'entrée `outil.<nom>` du groupe `estran.modules`. Les
   outils livrés sont déclarés exactement ainsi ; un plugin cassé est écarté sans arrêter
   l'agent. La classe reçoit les ressources (`RessourcesOutils`) si elle dérive d'`OutilBase`
   ou expose `creer(ressources)` ; `disponible(ressources)` la retire quand sa ressource
   manque (canal, kanban, RAG, messagerie).
3. **Outils de base** (`modules/outils`) :
   - fichiers : `lire_fichier`, `ecrire_fichier`, `lister_dossier`, `chercher_fichiers`
     (lecture ou écriture), `supprimer_fichier` (suppression) ;
   - exécution : `executer_commande`, `executer_code` (exécution), toujours dans le bac à sable
     (ADR 0024) ;
   - web : `chercher_web` (DuckDuckGo HTML, ou SearXNG auto-hébergé ; gratuit et sans compte)
     et `lire_page` (HTML vers Markdown, PDF et bureautique par les extracteurs du RAG),
     catégorie réseau ;
   - internes : `chercher_documents` (RAG), `lister_cartes`, `creer_carte`,
     `notifier_proprietaire`, `envoyer_message_agent` (branché quand le bus du lot 6 existe) ;
     le rappel de la mémoire et de la bible reste l'outil `rappel` du lot 2, qui déclare
     désormais `categories`.
   `notifier_proprietaire` est classé « écriture » et non « envoi externe » : son seul
   destinataire est le propriétaire, par ses canaux autorisés.
4. **Dossiers autorisés** (`config/outils.yaml`, `EspaceFichiers`) : chaque agent a, par
   projet, un dossier de travail en écriture ; s'y ajoutent les dossiers généraux et ceux du
   projet, en lecture seule sauf `ecriture: true`. Un chemin est résolu (`..`, liens
   symboliques) avant d'être comparé aux racines ; tout le reste est refusé (ET-SBX-03). Les
   dossiers portent un nom, le même dans les outils de fichiers (`docs/…`) et dans le bac
   (`/dossiers/docs`).
5. **Données externes** : contenu de fichier, de page, de sortie de commande ou de serveur
   MCP est rendu dans une balise `<donnees source=…>` qu'il ne peut pas fermer (ET-SEC-04).
   Le web refuse les adresses privées, locales et de bouclage à chaque redirection, pour que
   l'API locale ne soit pas joignable par ce biais.
6. **MCP** : SDK officiel `mcp` 2.3.0, épinglé exactement (comme LiteLLM). Chaque serveur
   (`stdio` ou Streamable HTTP) est démarré par l'agent dans sa boucle d'événements, une tâche
   par serveur ; ses outils sont ajoutés à la boucle par `BoucleAgentique.inscrire_outils`.
   Seuls ceux de `outils_exposes` sont exposés (vide : aucun ; `*` : tous), nommés
   `mcp_<serveur>_<outil>`. Leurs catégories viennent de `outils.yaml`, jamais des annotations
   du serveur ; sans catégorie, un outil MCP est traité comme à risque
   (`modification_fichiers`, donc sur approbation par défaut). Les secrets sont lus au
   lancement et passés par variables d'environnement ou en-têtes : le modèle ne voit que leur
   nom (ET-SEC-03). Un serveur en panne n'empêche pas les autres.
7. **Résultats longs** (EF-OUT-06) : la boucle coupe un résultat au-delà de
   `boucle.longueur_resultat_max` et le signale avec la référence de l'action ; le journal
   d'actions garde le texte entier, et la compaction (ADR 0017) l'archive en mémoire.

## Conséquences

- La recherche web DuckDuckGo dépend d'une page HTML qui peut changer ; SearXNG est le repli
  conseillé pour un usage intensif.
- Les serveurs MCP `stdio` tournent avec les droits de l'utilisateur, hors bac à sable : on ne
  configure que des serveurs de confiance. Les lancer dans le bac est une suite possible.
- Un agent relit `outils.yaml` à chaud (dossiers, réseau, limites, web) ; les serveurs MCP ne
  changent qu'au redémarrage de l'agent.
