# ADR 0085 : carte du kanban simplifiée

- Statut : proposée
- Date : 2026-12-15
- Demande : Guillaume, 15 décembre (six corrections de l'interface, point 4)

## Contexte

Une carte de « Travaux en cours » montrait sa description entière, l'extrait du livrable,
l'état, la priorité, la tentative, le projet, un lien « Ouvrir la conversation » et deux
boutons (« Détail », « Déplacer »). On ne voyait pas d'un coup d'œil ce que faisait la tâche.

## Décision

1. **Titre** : il ouvre la conversation de la carte quand elle en a une (`conversation` dans
   la réponse du kanban), sinon il reste du texte.
2. **Une ligne « ce qui se passe »** (`vues.resumes_cartes`) : la même phrase que l'équipage
   (ADR 0083, `vues.resume_carte`) pour une carte active, « Pas encore commencée » pour une
   carte à faire, « Résultat livré » pour une carte terminée. Une icône marine d'état la
   précède (ADR 0081) et l'état est dit en texte masqué visuellement.
3. **Fichiers** : une carte qui a écrit des fichiers nomme le premier (« rapport.md et 1
   autre »), avec un lien vers la conversation où ils s'ouvrent (ADR 0084).
4. **Attributs** : l'agent (vue de tous les agents), le projet, et seulement ce qui sort de
   l'ordinaire : priorité 1, nouvelle tentative (« tentative 2 sur 3 »).
5. **Menu « Actions de « titre » »** (bouton ⋯) : « Ouvrir la conversation », « Voir le
   détail » (fenêtre de l'ADR 0060, inchangée) et « Déplacer vers » avec les états permis.
   L'annulation garde sa confirmation.

## Conséquences

- La description, le livrable et l'historique restent dans le détail et dans la conversation :
  rien n'est perdu, tout reste visible dans l'interface.
- Une seule requête de plus par agent et par lecture du kanban (dernières actions), comme
  pour l'équipage.
