# ADR 0071 : tâches confiées par des issues GitHub

- Statut : proposée
- Date : 2026-12-11

## Contexte

Guillaume veut que Claude (le coordinateur de ses projets, qui tourne dans le cloud) puisse
déléguer des tâches à Estran. L'API locale d'Estran n'écoute que sur la boucle locale
(ET-SEC-06) et l'environnement de Claude ne joint que quelques hôtes, dont GitHub. Les
webhooks existants (ADR 0025) demanderaient d'exposer Estran sur Internet. Exposer un
serveur MCP d'Estran à Claude aussi.

Les deux ont en revanche accès au même dépôt GitHub. Depuis l'ADR 0070, Estran sait y
travailler sur une branche et ouvrir une demande de fusion.

## Décision

1. **Nouveau type de déclencheur `github`** dans `planification.yaml` : dépôt
   (`propriétaire/nom`), étiquette (`estran` par défaut), auteurs autorisés (obligatoires),
   jeton dans `secret` (coffre ; « fine-grained token » limité au dépôt, Issues en lecture
   et écriture) et période de relève dans `intervalle` (5 min par défaut).
2. **Relève par scrutation**, depuis le planificateur du superviseur : connexions sortantes
   seulement vers `api.github.com`, rien à exposer, rien à payer. Les demandes de fusion
   sont écartées.
3. **Une carte par issue**, une seule fois : la clé de réservation est
   `issue:<dépôt>#<numéro>` et les issues prises sont gardées dans l'état du déclencheur
   (`instantane.issues`), conservé même si la définition du déclencheur change. Le modèle
   de carte reçoit `{donnees.numero}`, `{donnees.titre}`, `{donnees.texte}`,
   `{donnees.url}`, `{donnees.auteur}`.
4. **Seuls les auteurs autorisés** sont pris en compte (comparaison sans casse) : le texte de
   leur issue devient la consigne de la carte. Les commentaires de l'issue ne sont pas lus.
   Une issue d'un autre auteur, même étiquetée, est ignorée.
5. **Retour dans l'issue** : un accusé de réception (« Pris en charge par Estran : carte
   … ») dès la création, puis, quand la carte est terminée, annulée ou bloquée, un
   commentaire avec son état, son motif et le livrable du dernier reçu (ADR 0057), tronqué
   à 6000 caractères (`commenter_resultat`, vrai par défaut). Une seule fois.
6. **Budgets** : comme un déclencheur périodique, aucune carte n'est créée quand un plafond
   de l'agent ou du projet est atteint ; l'issue est reprise à la relève suivante.

## Conséquences

- Claude délègue en ouvrant une issue étiquetée `estran` avec le compte de Guillaume, puis
  suit la demande de fusion qu'Estran ouvre (« Closes #N » ferme l'issue à la fusion).
- Délai de prise en charge : jusqu'à l'intervalle de relève.
- Le jeton du déclencheur et celui des outils git peuvent être le même jeton
  « fine-grained » (Contents, Pull requests, Issues).
- Quelqu'un qui peut modifier le texte d'une issue d'un auteur autorisé (collaborateur du
  dépôt) peut changer la consigne : à réserver à un dépôt dont on contrôle les
  collaborateurs.
