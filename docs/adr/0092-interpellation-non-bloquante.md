# ADR 0092 : interpellation non bloquante du propriétaire

- Statut : proposée
- Date : 2026-12-16
- Demande : Guillaume, 16 décembre (issue #138, second volet ; le premier est l'ADR 0089)

## Contexte

Toute sollicitation du propriétaire passait par une demande d'approbation qui fige la carte en
« En attente d'approbation ». Pour une question d'arbitrage (« puis-je promettre le 20 ? »,
« quel ton pour ce courriel ? »), l'agent peut souvent avancer sur le reste : le figer gaspille
du temps, et le pousse à trancher seul pour ne pas bloquer.

## Décision

1. **Outil `interpeller_proprietaire(question, categorie, contexte)`**, proposé au modèle dès
   qu'un registre d'approbations existe (dans le noyau des tiroirs, ADR 0091). `categorie` est
   l'une des cinq catégories d'engagement (ADR 0089) ou `arbitrage`.
2. **Une demande de nature `question`** (`NatureDemande.QUESTION`) dans `commun.db` : même
   table, même journal de contrôle chaîné, même délai que les approbations ; question dans
   `raison`, contexte dans `consequences`, catégorie dans `parametres`. Elle apparaît dans
   « En attente de vous » et dans le fil de la conversation, et part sur le canal du
   propriétaire (`/repondre <demande> <réponse>` sur Telegram).
3. **La carte ne change pas d'état.** L'outil est traité par la boucle (idempotent par sa clé
   d'action) et rend aussitôt « question transmise, continue ce qui n'en dépend pas ».
4. **Réponse** : `ReponseApprobation.REPONDUE` avec le texte en commentaire, depuis
   l'interface, Telegram ou la CLI. Le centre de contrôle et l'API envoient alors à l'agent un
   message `MESSAGE` adressé à la carte (`carte=<id>`). `FileMessagesProprietaire` garde un
   message adressé jusqu'à ce que la boucle de cette carte vide la file : il n'atterrit pas dans
   une autre carte. La boucle le lit comme tout `<message_proprietaire>`.
5. **Sans réponse** dans le délai : la demande expire et l'agent reçoit « pas de réponse,
   choisis l'option la plus prudente et réversible, et dis-le » ; la carte n'est pas touchée.
6. Une question ne s'approuve ni ne se refuse, et une approbation ne se « répond » pas : l'API
   rend 422, le centre de contrôle l'explique.

## Conséquences

- Contrats inchangés ; `NatureDemande` et `ReponseApprobation` gagnent une valeur chacun
  (colonnes texte, sans migration). L'interface sait répondre par écrit à une question.
- La file des messages adressés vit en mémoire du processus d'agent : une réponse arrivée
  pendant que l'agent est arrêté reste lisible dans l'interface et le journal, mais n'est pas
  rejouée à la reprise de la carte. À reprendre si le cas se présente.
