# ADR 0089 : catégories d'engagement du contrôleur indépendant

- Statut : proposée
- Date : 2026-12-15
- Demande : Guillaume, 15 décembre (issue #138, premier volet)

## Contexte

Le contrôleur indépendant (ADR 0020, `core/politique.py`) vérifie qu'une action à risque sert
la demande d'origine et respecte les règles. Ses consignes parlaient du périmètre de la
demande, mais pas de ce qui engage le propriétaire vis-à-vis d'autrui : un courriel qui promet
une date, un document qui avance un prix, un avis écrit sur quelqu'un. Ces actions peuvent
être dans le périmètre de la demande tout en engageant le propriétaire sans son accord.

## Décision

1. **Cinq catégories d'engagement** (`politique.ENGAGEMENTS`) : `echeance` (date ou échéance
   promise), `montant` (chiffre ou budget engagé), `promesse` (promesse ou contrat),
   `avis_personne` (avis sur une personne), `irreversible` (décision irréversible).
2. **Consignes** : le contrôleur vérifie toujours ces cinq catégories. Une action qui en engage
   une sans que la demande d'origine le prévoie explicitement est « douteuse », donc soumise
   au propriétaire (circuit d'approbation inchangé).
3. **Réponse** : le JSON du contrôleur gagne une clé facultative `engagements` (liste de clés).
   `lire_avis` ajoute leurs libellés au motif (« … (engage : date ou échéance promise) »), que
   le propriétaire lit dans la demande d'approbation. Une clé inconnue est ignorée ; une
   réponse sans la clé reste valable (modèles qui ne la donnent pas).

## Conséquences

- Aucun changement de contrat, de schéma ni de configuration : seules les consignes et la
  lecture de l'avis changent. Le contrôleur n'est toujours consulté que pour les catégories
  d'action à risque (`controleur.categories`), la lecture reste hors contrôle.
- Les consignes s'allongent d'environ 90 tokens par contrôle.
- Le second volet de l'issue #138 (interpeller le propriétaire sans bloquer la boucle, outil
  `interpeller_proprietaire`, « En attente de vous ») fera l'objet d'une décision séparée.
