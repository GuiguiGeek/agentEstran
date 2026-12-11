# ADR 0059 : demandes en langage courant et répartiteur

- Statut : proposée
- Date : 2026-12-10

## Contexte

Aux premiers essais sous Windows, Guillaume trouve très peu ergonomique de confier une tâche :
il faut ouvrir le kanban d'un agent et remplir le formulaire « Nouvelle carte » (projet,
titre, description, critères, priorité), agent par agent. Il veut une zone de saisie unique,
de type prompt, accessible partout, et qu'Estran choisisse l'agent ou le propose.

Contraintes : aucun surcoût (un modèle local suffit), rien créé sans l'accord du
propriétaire, RGAA, et coexistence avec le routage par complexité (ADR 0022) et l'annuaire
des agents (ADR 0027).

## Décision

1. **Proposer, puis envoyer.** `POST /api/demandes/proposer` rend un agent, un motif, une
   confiance et une carte pré-remplie, sans rien écrire. L'interface montre la proposition ;
   le propriétaire change d'agent ou retouche la carte, puis l'envoie par la route habituelle
   `POST /api/agents/{agent}/cartes`. Le formulaire détaillé du kanban reste disponible.
2. **Ordre de décision** (`core/repartition.py`) : agent imposé ou cité (`@nom`), agent
   unique, modèle de répartition, puis repli par mots communs avec les profils, puis
   `principal`. Les agents suspendus ne sont pas proposés ; les agents arrêtés le sont (la
   carte attend dans leur kanban).
3. **Modèle du rôle « repartition »** dans `roles.yaml`, facultatif : à défaut, celui du
   « classement » (léger, souvent local). Il reçoit l'annuaire (titre, rôle, description,
   compétences, projets) et les projets existants, et répond en JSON. La demande est balisée
   comme donnée. L'assistant de premier lancement l'affecte au modèle léger.
4. **La demande n'est jamais réécrite** : elle devient la description de la carte ; le
   modèle ne propose que le titre, le projet, la priorité et les critères. Ce que l'agent
   reçoit est donc exactement ce que le propriétaire a écrit.
5. **Coût et ressources** : l'appel passe par la passerelle des modèles si le superviseur en
   a lancé une (ADR 0052), attend son tour pour un modèle local (ADR 0040) et son coût est
   compté à l'agent proposé. Un événement `repartition.decision` le trace. L'API lancée seule
   (`estran interface`) lit `modeles.yaml` et `roles.yaml` à côté d'`interface.yaml`.
6. **Interface** : bouton « Nouvelle demande » dans l'en-tête de chaque page (fenêtre
   modale) et zone en tête de l'accueil (`composants/Demande.tsx`, autonome). Le focus va au
   titre de la proposition puis au message de confirmation, chaque étape est annoncée, et le
   lien « Voir le kanban de <agent> » ouvre `#/kanban/<agent>`.

## Conséquences

- Une demande se confie en deux clics : « Préparer la demande », puis « Envoyer à … ».
- Le choix de l'agent reste visible et réversible avant l'envoi ; le motif est affiché.
- Si l'agent est changé après la proposition, le coût de la proposition reste compté à
  l'agent d'abord proposé (quelques centimes au plus, nul en local).
- Suites prévues, en PR séparées : création et fiche détaillée des tâches planifiées ;
  outils pour créer et modifier chaque élément de l'interface par une demande ; dialogue
  vocal (dictée et lecture de la réponse).
