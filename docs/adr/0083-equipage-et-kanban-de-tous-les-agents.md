# ADR 0083 : équipage et kanban de tous les agents

- Statut : proposée
- Date : 2026-12-15
- Demande : Guillaume, 15 décembre (six corrections de l'interface, point 3)

## Contexte

La barre latérale ne listait que les conversations récentes : on ne voyait pas quel agent
travaillait, sur quoi, ni comment y aller. L'état d'un agent (`EtatAgent` : actif, suspendu…)
ne dit pas sur quelle carte il travaille, et « Travaux en cours » ne montrait qu'un agent à la
fois (liste « Agent »).

## Décision

1. **Équipage dans `GET /api/menu`** : une entrée par agent (`vues.equipier`), calculée à
   partir de ses cartes et du journal :
   - `etat` : `attend` (une carte attend votre accord), `travaille` (en cours), `controle` (en
     validation), `bloque`, ou `repos` ; ce qui attend le propriétaire passe d'abord ;
   - `carte` (id, titre, suivie ou non dans une conversation), `action` (ce qui se passe, en
     une ligne), `depuis` (date de la dernière action), `actives` (cartes actives).
2. **Une ligne d'action en langage courant** (`vues.phrase_action`, `vues.resume_carte`) :
   « Écrit docs/adr/0083.md », « Cherche sur le web « marées » », « Attend votre accord :
   publie « Version 0.7 » ». Elle se calcule sur la dernière action de la carte (une requête
   par agent, sans lire les résultats) ou sur la demande d'approbation en attente ; un outil
   inconnu (serveur MCP) garde son nom. Les arguments sont tronqués à 60 caractères.
3. **Bloc « Équipage »** dans la barre latérale, au-dessus des conversations récentes : icône
   d'état marine (vagues, pavillon, longue-vue, rocher, lune ; ADR 0081), nom de l'agent, ligne
   d'action et durée. Un clic ouvre la conversation de la tâche, ou le kanban de l'agent. Un
   processus suspendu ou arrêté l'indique. En rail : une pastille par agent (initiale et icône
   d'état), le détail en info-bulle et en nom accessible. Sur téléphone : un résumé dans la
   barre du haut (« 1 attend votre accord, 2 au travail ») ouvre le tiroir.
4. **Rafraîchissement** : sur chaque changement du kanban (flux SSE), et au plus toutes les
   5 secondes quand le journal reçoit des actions.
5. **Kanban de tous les agents** : « Travaux en cours » lit les kanbans de tous les agents et
   montre par défaut « Tous les agents » (choix de Guillaume). Des boutons de filtre avec
   compteur remplacent la liste « Agent » ; `#/kanban/<agent>` ouvre le filtre d'un agent. Dans
   la vue de tous, chaque carte nomme son agent.

## Conséquences

- La ligne d'action servira aussi à la carte kanban simplifiée (PR suivante).
- Coût : une requête de lecture par agent et par lecture du menu (3 à 5 agents sur serveur,
  1 à 2 sur Pi).
