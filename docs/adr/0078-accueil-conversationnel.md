# ADR 0078 : accueil conversationnel, demandes et réponses dans un même fil

- Statut : proposée
- Date : 2026-12-12

## Contexte

Après les ADR 0059, 0064 et 0073, l'accueil offrait une zone de demande, mais la suite se
passait ailleurs : une fois la carte envoyée, il fallait aller dans « Travaux en cours »,
choisir l'agent, retrouver la carte, puis ouvrir son détail pour lire le résultat. Guillaume
juge ce flux trop centré sur le kanban : « très compliqué de trouver la réponse à un prompt ».
Il veut un accueil qui centralise les échanges, comme une conversation avec Claude : chaque
réponse et chaque résultat de tâche s'affiche dans le fil, et le kanban ne sert qu'à suivre
les tâches en cours. Maquette validée le 12 décembre.

## Décision

1. **Conversation** : un fil d'échanges entre le propriétaire et Estran, gardé dans
   `commun.db` (migration commune 0009, tables `conversation` et `echange_conversation`,
   `VERSION_SCHEMA_COMMUN` = 9). Un échange est un message du propriétaire (`texte`), une
   réponse d'Estran (`reponse`, avec les actions proposées), une tâche confiée (`tache`,
   agent + carte), un message remis à l'agent (`transmis`) ou le bilan d'actions (`bilan`).
2. **L'état d'une tâche n'est pas recopié** : la conversation garde le couple agent + carte
   et relit en direct le kanban, les actions, les accords demandés et le livrable de la
   dernière boucle (`vues.suivi_carte`). Une seule source de vérité, aucun crochet dans la
   boucle des agents.
3. **Une demande confiée devient aussitôt une carte** (avant : une carte proposée à relire
   puis envoyer). Le fil dit à quel agent, et pourquoi, et « Choisir un autre agent » annule
   la carte et la recrée chez un autre tant qu'elle n'a pas commencé. Les actions sur
   l'installation (tâche planifiée, réglage, agent…) attendent toujours d'être cochées
   (ADR 0073).
4. **Suite d'une conversation** : si la dernière tâche tourne encore (en cours, en
   validation, en attente d'accord), le message est remis à son agent (`TypeMessage.MESSAGE`).
   Sinon c'est une nouvelle demande : le même agent garde la main (décideur `suite`), sauf
   `@nom` ou agent choisi, et la carte reçoit en description le rappel des échanges
   précédents et des résultats (1 500 caractères au plus par résultat).
5. **Cartes créées ailleurs** (kanban, Telegram, issue, tâche planifiée) : rattachées à la
   lecture de la liste, une conversation par carte du propriétaire, une par tâche
   planifiée (`auteur` = `declencheur:<nom>`). Sous-tâches, cartes d'agents, propositions de
   la veille et cartes annulées non rattachées sont exclues. Le rattachement ne relit que les
   kanbans qui ont changé (signature nombre + révisions).
6. **Interface** : l'accueil `#/` sert à écrire une nouvelle demande et garde « En attente de
   vous » ; `#/conversation/<id>` montre le fil (titre de la conversation en h1), la saisie en
   bas (Ctrl+Entrée envoie, choix d'agent, dictée, conversation vocale qui lit les réponses et
   les résultats) ; `#/conversations` liste et cherche (titre, demandes, réponses), archivées
   comprises sur demande. La barre latérale remplace « Récents » par « Conversations
   récentes » avec une recherche et l'état de chacune (« Attend votre accord » en gras). Les
   accords se donnent dans le fil, avec la consigne facultative en cas de refus (composant
   partagé `CarteApprobation`).
7. **Travaux en cours** ne montre plus que les tâches actives : Terminé et Annulé sont
   masqués par défaut (une case les réaffiche) et chaque carte ouvre sa conversation
   (`#/conversation/de-carte/<agent>/<carte>`).
8. Les fiches des agents quittent l'accueil pour la page Agents : suspendre un agent reste à
   deux clics (Agents, Suspendre), créer une tâche à un clic (Envoyer), EF-GUI-04 tient.

## Conséquences

- Routes `GET|POST /api/conversations`, `GET|PATCH /api/conversations/{id}`,
  `POST …/messages`, `POST …/actions`, `POST …/taches/{echange}/agent`,
  `GET /api/conversations/de-carte/{agent}/{carte}`. `POST /api/demandes` et `/executer`
  restent pour les autres clients (Telegram, scripts).
- Le fil se relit à chaque changement de kanban (flux SSE) et à la fréquence « agents »
  tant qu'une tâche est à faire ou en cours ; les changements d'état et les nouveaux messages
  sont annoncés aux lecteurs d'écran.
- `GET /api/menu` ne sert plus que le budget du mois dans l'interface ; sa liste `recents`
  reste pour compatibilité.
- Une conversation n'est jamais supprimée, seulement archivée : ses cartes vivent dans les
  kanbans des agents, que les points de sauvegarde gardent déjà.
- À voir ensuite : réponses en flux (texte qui s'écrit), pièces jointes dans la saisie,
  conversation par issue GitHub (ADR 0071).
