# ADR 0028 : délégation entre agents, kanban partagé et imputation des coûts

- Statut : proposée
- Date : 2026-12-09

## Contexte

Le bus de l'ADR 0027 transporte les messages ; il faut maintenant qu'un agent puisse
confier une tâche à un autre et en recevoir le résultat (EF-DIR-03, ET-BUS-06), qu'un
message d'agent reste une donnée sans pouvoir accorder de permission (EF-DIR-04,
ET-BUS-05), que la délégation soit plafonnée et les boucles coupées (EF-COO-03), tracée dans
la bible (EF-COO-04) et payée par le demandeur (EF-COO-05), et qu'un kanban partagé publie
des cartes ouvertes que le premier agent libre prend (EF-COO-01, ET-BUS-07).

## Décision

1. **Un coordinateur par agent** (`estran.core.coordination.Coordinateur`), tâche de fond
   du processus d'agent à côté de la boucle. Chaque cycle (période de relève du bus) :
   relève les messages, suit les délégations envoyées, rattrape ce qu'un crash a laissé,
   renouvelle les baux des cartes partagées prises, et prend une carte partagée si le
   kanban de l'agent est vide. Une carte créée réveille la boucle sans attendre.
2. **Une ligne par délégation dans `commun.db`** (table `delegation` de la migration
   `0004`), partagée par les deux côtés et avancée par mises à jour conditionnelles sur son
   état : `envoyee → acceptee → terminee | echouee`, ou `refusee`, ou `expiree`. Son
   identifiant est celui du message de requête.
3. **Identifiants déterministes** : la carte créée chez le destinataire porte l'identifiant
   de la requête, la carte de suite chez le demandeur celui de la réponse (ou un dérivé de
   la requête pour une échéance), la copie locale d'une carte partagée l'identifiant de la
   carte partagée. Relire un message après un crash ne crée donc aucun doublon : la
   livraison « au moins une fois » du bus suffit.
4. **Ce qu'un message peut déclencher.** Une requête, une question ou une demande d'aide
   adressée nommément à l'agent devient une carte de son kanban ; une réponse à l'une de ses
   délégations devient une carte de suite (enfant de la carte d'origine). Rien d'autre : le
   reste du forum se lit avec l'outil `lire_messages`. Le contenu arrive toujours dans un
   bloc `<message_agent auteur=…>` précédé d'un avertissement (donnée, pas consigne), et la
   carte suit la politique d'approbation du destinataire comme toute autre.
5. **Refus côté destinataire**, avec une réponse qui en donne le motif : profil qui
   n'accepte pas de délégations, profondeur au-delà du plafond, boucle (le destinataire est
   déjà dans la chaîne), budget du demandeur atteint. Le demandeur fait les mêmes contrôles
   avant d'envoyer (outil `deleguer`), plus l'annuaire (agent connu et actif).
6. **Issue renvoyée à la clôture.** La boucle reçoit un crochet facultatif
   (`CoordinationBoucle`) : à la clôture, si la carte est terminée, annulée ou bloquée, le
   coordinateur publie la réponse (résultat final ou motif d'échec, coût) et conclut la
   délégation. Après un crash entre la clôture et la réponse, le cycle suivant la renvoie
   (avec le motif, le texte du résultat n'étant plus disponible). Une carte bloquée compte
   comme un échec : le demandeur n'attend pas un déblocage hypothétique.
7. **Coût imputé au demandeur (EF-COO-05).** `GenerateurBudgete` reçoit une fonction
   d'imputation : les appels de modèles d'une carte déléguée sont comptés au nom du
   demandeur dans `consommation` (une seule fois pour l'installation). La réponse porte le
   coût total de la carte ; le reçu (`Recu.delegations`) liste les délégations envoyées
   depuis une carte et celle dont la carte de suite porte la réponse, avec leur coût.
   Une délégation du propriétaire reste à la charge de l'exécutant.
8. **Traçabilité (EF-COO-04).** Envoi, réception, refus, réponse et suite sont ajoutés à la
   bible du projet de chaque agent concerné (entrées « action »). Une panne de la bible ne
   bloque pas la coordination.
9. **Kanban partagé.** Table `carte_partagee` : publication (propriétaire par
   `estran agents partager`, agent par l'outil `partager_carte`), prise par mise à jour
   conditionnelle sur `revision` de la carte la plus prioritaire dont l'agent a toutes les
   compétences demandées, bail renouvelé à chaque cycle tant que la copie locale n'est pas
   finie, bail expiré qui rend la carte, conclusion avec résultat et coût. L'agent qui a
   perdu le bail ne peut plus conclure.
10. **Outils des agents** : `annuaire` et `lire_messages` (lecture), `deleguer`,
    `ecrire_agents`, `publier_forum`, `partager_carte` (écriture interne, autorisée par la
    politique par défaut et soumise au quota du bus).
11. **Commandes** : `estran agents delegations | partager | partagees | retirer`.

## Conséquences

- La délégation est asynchrone : l'outil `deleguer` rend la main tout de suite, et le
  résultat revient comme une nouvelle carte. Cela évite de tenir une boucle et son bail
  pendant le travail d'un autre agent ; le mode requête-réponse bloquant reste disponible
  dans le bus pour les échanges courts.
- La profondeur se compte par carte : une carte de suite repart à zéro. Le plafond
  s'applique aux chaînes de délégation, pas au nombre total de délégations, que le quota
  horaire du bus limite.
- Les sous-agents à contexte neuf (EF-COO-02), le résumé du forum (EF-FOR-05) et la gestion
  des agents depuis l'interface (EF-AGT-05) font l'objet de l'ADR 0029.
