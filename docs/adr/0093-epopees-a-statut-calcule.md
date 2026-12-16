# ADR 0093 : épopées du kanban à statut et avancement calculés

- Statut : proposée
- Date : 2026-12-16
- Demande : Guillaume, 16 décembre (issue #139)

## Contexte

Le kanban (ADR 0006) a des cartes, des sous-cartes et un graphe acyclique de dépendances
entre cartes. Pour piloter un chantier de plusieurs cartes, il manquait un niveau au-dessus
dont personne, et surtout pas un agent, ne puisse déclarer la fin tant que le travail n'est pas
fait.

## Décision

1. **Tables** (migration agent `0008`) : `epopee` (projet, titre, description),
   `epopee_dependance` (acyclique, même contrôle `cree_un_cycle` que les cartes) et
   `carte.epopee_id` (facultatif, `SET NULL` si l'épopée disparaît). Export du dépôt d'état :
   `kanban/epopees.jsonl` et `kanban/epopees_dependances.jsonl`.
2. **Rien de stocké pour le statut.** `core.kanban.statut_epopee` le calcule à chaque lecture
   à partir des cartes rattachées, les annulées mises à part : `termine` si toutes les autres
   sont terminées (au moins une) ; `bloque` si l'une est bloquée ; `en_cours` dès qu'une a
   quitté « À faire » ; `a_faire` sinon, y compris sans carte. Avancement = terminées / total.
   Aucune opération ne fixe le statut : une épopée ne peut pas être « terminée » avec une
   carte ouverte.
3. **Prise de carte** : `prendre_prochaine` ne démarre pas une carte dont l'épopée requiert une
   épopée non terminée (calcul SQL équivalent, dans la même requête que les dépendances de
   cartes). Une épopée requise sans carte n'est pas terminée.
4. **Contrat** `Epopees` 0.1.0 (créer, lire, lister, dépendances), implémenté par
   `KanbanSQLite` ; le contrat `Kanban` 0.3.0 ne change pas, `Carte` gagne le champ
   facultatif `epopee` et `modifier` accepte `epopee` (rattacher, ou `None` pour détacher).
5. **Où les voir** : `GET /api/agents/{agent}/kanban` rend `epopees` (statut, avancement) ;
   `POST /api/agents/{agent}/epopees` et `POST …/cartes/{id}/epopee` ; la page Kanban montre
   une section « Épopées » avec une jauge accessible ; CLI `estran epopees
   lister|creer|dependance|rattacher`.

## Conséquences

- Les épopées vivent dans le kanban d'un agent, comme ses cartes : une épopée ne regroupe pas
  les cartes de plusieurs agents (à revoir avec le kanban partagé si le besoin vient).
- Pas encore d'interface pour créer une épopée ou y ranger une carte : API et CLI seulement.
