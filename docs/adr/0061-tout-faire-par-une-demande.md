# ADR 0061 : tout faire par une demande en langage courant

- Statut : proposée
- Date : 2026-12-10

## Contexte

L'ADR 0059 permet de confier un travail à un agent depuis une seule zone de saisie. Guillaume
veut aller plus loin : pouvoir tout faire depuis cette zone, par des phrases, y compris créer
et modifier les éléments de chaque onglet (tâches planifiées, agents, sources de
connaissances, bible, réglages…), et obtenir des réponses à ses questions sur l'installation.

Contraintes : rien d'irréversible sans accord, un petit modèle local doit suffire, aucune
nouvelle dépendance, et l'interface classique reste la référence (mêmes validations).

## Décision

1. **Un catalogue fermé d'actions** (`api/pilotage.py`), 18 aujourd'hui : confier une tâche ;
   créer, modifier, activer, supprimer, lancer une tâche planifiée ; créer, cloner,
   suspendre, reprendre, supprimer un agent ; écrire à un agent ; ajouter ou retirer une
   source de connaissances ; noter une décision dans la bible ; changer un réglage de
   n'importe quel fichier de configuration (chemin pointé) ; créer un point de sauvegarde ;
   changer l'état d'une carte. Chaque action a ses paramètres validés par Pydantic, une
   description en clair, une vérification à blanc et une exécution qui passe par les mêmes
   fonctions que l'interface classique (configuration commentée et sauvegardée dans
   `config/.precedent/`, gestion des agents, kanban, bible, sources, points de sauvegarde).
2. **Le modèle propose, le propriétaire dispose.** `POST /api/demandes` envoie au modèle du
   rôle « repartition » l'état résumé de l'installation (agents, tâches planifiées, sources,
   projets, cartes ouvertes, fichiers de configuration) et le catalogue ; il répond en JSON
   `{reponse, actions}`. Les actions inconnues sont écartées, chaque action restante est
   décrite et vérifiée à blanc : une action impossible est montrée avec sa raison et ne peut
   pas être cochée. Les actions qui suppriment ou touchent aux réglages sont signalées.
   `POST /api/demandes/executer` n'exécute que les actions cochées, dans l'ordre.
3. **Réponses aux questions** : le champ `reponse` s'affiche tel quel (et sera lu à voix
   haute avec le dialogue vocal, ADR 0062).
4. **Replis** : sans modèle ou avec une réponse illisible, la demande est confiée à un agent
   comme dans l'ADR 0059. Le coût de l'appel est compté à l'agent proposé, sinon au
   « proprietaire ». Événements `pilotage.demande` et `pilotage.action`.

## Conséquences

- La zone de demande devient le point d'entrée unique ; l'interface classique reste là pour
  relire et ajuster.
- Le catalogue s'étend action par action, avec son test ; le modèle ne peut rien faire
  d'autre que proposer.
- Le prompt grossit avec l'installation : l'état résumé est borné (20 cartes ouvertes).
