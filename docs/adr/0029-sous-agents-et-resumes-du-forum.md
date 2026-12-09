# ADR 0029 : sous-agents à contexte neuf et résumés du forum

- Statut : proposée
- Date : 2026-12-09

## Contexte

Les ADR 0027 et 0028 ont donné aux agents un bus, la délégation et un kanban partagé. Il
reste deux exigences du lot 6 qui touchent au contexte des agents :

- un agent DOIT pouvoir créer un sous-agent à contexte neuf pour une mission courte, qui
  rend un épisode puis disparaît (EF-COO-02). Techniquement : un processus enfant éphémère,
  avec un profil réduit (outils et budget hérités ou restreints, jamais élargis), qui renvoie
  un épisode structuré : résultat, décisions, actions, coût (ET-BUS-08) ;
- le forum DEVRAIT être résumé périodiquement par un modèle léger, et les résumés indexés
  dans le RAG des abonnés (EF-FOR-05, ET-BUS-10).

## Décision

### Sous-agents

1. **Outil `sous_agent`** (`estran.core.sous_agents.OutilSousAgent`) offert à chaque agent
   dont le profil le permet (`sous_agents: true` dans `agents.yaml`, section
   `sous_agents.actif`). L'appel est synchrone : la boucle du parent attend l'épisode, dans
   la limite de `sous_agents.delai_s` (600 s par défaut). Au plus `sous_agents.simultanes`
   sous-agents par agent (2).
2. **Processus enfant** : `python -m estran sous-agent <parent>` reçoit la mission en JSON
   sur l'entrée standard et rend l'épisode en JSON sur la sortie standard. Son contexte vit
   dans `agents/<parent>/sous-agents/<mission>/` (kanban et journal de boucle temporaires,
   migrés à la création) et est **effacé à la fin**, quelle que soit l'issue. Au-delà du
   délai plus une marge de 30 s, le parent arrête le processus et efface ce dossier.
3. **Profil réduit, jamais élargi.** Le sous-agent agit sous le nom du parent (mêmes règles
   de `politique.yaml`, mêmes dossiers de travail, même RAG en lecture) mais :
   - ses outils sont ceux du parent, restreints à la liste demandée ; un outil que le parent
     n'a pas est refusé avant tout lancement ;
   - il n'a jamais les outils de coordination (`deleguer`, forum, kanban partagé…), de
     mémoire (`rappel`, `competence`), de kanban, de notification, ni `sous_agent` lui-même :
     la profondeur est de 1 et rien ne sort du contexte éphémère sinon par l'épisode ;
   - il ne peut pas attendre d'approbation : une action que la politique soumettrait au
     propriétaire lui est refusée, avec la consigne de la décrire dans son résultat. Le
     parent la refera en passant par le circuit habituel ;
   - pas de serveurs MCP, pas de curation ni de compaction persistantes.
4. **Budget.** Le plafond d'une mission est le plus petit de la demande, de
   `sous_agents.plafond_cout` (0,5 par défaut) et de ce qui reste du budget de la carte du
   parent (d'après le registre de consommation). Toute la consommation du sous-agent,
   validation comprise, est **rattachée à la carte du parent** et payée par qui paie cette
   carte (le demandeur pour une carte déléguée, ADR 0028). Le coût rendu par l'épisode
   s'ajoute au coût de la boucle du parent : il compte pour le plafond de la carte et
   apparaît dans son reçu (`Recu.cout`, et `Recu.sous_agents` pour le résumé de chaque
   épisode).
5. **Épisode** (`Episode`) : statut (`reussi`, `echec`, `bloque`, `delai`), motif, résultat
   (8 000 caractères au plus rendus au modèle du parent), décisions, actions, coût, tokens,
   tours, durée et outils utilisés. Un échec du processus devient un épisode en échec : le
   parent garde toujours la main.

### Résumés du forum

6. **Chaque agent vérifie ses salons** (ceux de ses abonnements) toutes les
   `resumes.verification_s` secondes, dans une tâche de fond de son processus.
7. **Un seul agent résume un salon donné** : la réservation se fait sur un curseur
   `resume:<salon>` de la table `curseur` de `commun.db` (rang du dernier message résumé,
   date du résumé), sous transaction exclusive. Un résumé est réservé quand l'intervalle
   `resumes.intervalle_minutes` est passé et que le salon a au moins `resumes.messages_min`
   nouveaux messages non modérés ; au plus `resumes.messages_max`, les plus récents. Un échec
   du modèle rend la réservation. Aucune migration n'est nécessaire.
8. **Modèle du rôle `resume_forum`** (`roles.yaml`, léger par défaut). Les messages lui sont
   présentés comme des données balisées (`<message_agent auteur=…>`, ET-BUS-05). Le coût est
   compté à l'agent qui résume ; un plafond de budget atteint suspend ses résumés.
9. **Un fichier Markdown par résumé** dans `<racine>/forum/resumes/<salon>/`, nommé par date
   et rang, avec la période, le nombre de messages, les auteurs et l'agent qui l'a produit.
   Le fichier est écrit puis renommé (jamais de fichier à moitié écrit).
10. **Indexation par chaque abonné** : quand l'embedding local est installé, chaque agent
    indexe le dossier de chacun de ses salons dans son `rag.db`, comme source `forum-<salon>`
    (indexation incrémentale du connecteur de dossier). Les résumés se trouvent alors avec
    l'outil `chercher_documents`. Sans embedding, les fichiers restent lisibles par
    `estran forum resumes`.

## Conséquences

- Un agent peut isoler une sous-tâche bruyante (lecture de nombreux fichiers, recherche)
  sans charger son propre contexte, et sans risque d'élargir ses droits ni son budget.
- Le sous-agent démarre un interpréteur Python : quelques centaines de millisecondes et
  quelques dizaines de Mo par mission. C'est voulu (isolation, contexte vraiment détruit) ;
  sur Raspberry Pi, `simultanes` peut être ramené à 1.
- Les actions qui demandent le propriétaire ne sont jamais faites par un sous-agent : la
  mission doit être préparatoire, ou le parent reprend la main.
- Le dossier `rag.db` d'un agent qui n'en avait pas est créé par la première indexation des
  résumés ; l'outil `chercher_documents` apparaît au prochain démarrage de l'agent.
- Reportés : création, clonage, suspension et suppression d'agents depuis la configuration
  (EF-AGT-05) et files partagées avec priorité et quota par agent (EF-AGT-04), dans une PR
  suivante ; export « un fichier par fil » du forum dans le dépôt d'état.
