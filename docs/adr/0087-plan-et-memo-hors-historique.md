# ADR 0087 : plan coché et mémo hors historique

- Statut : proposée
- Date : 2026-12-15
- Demande : issue #137 (comparaison avec l'architecture « Brouillon »)

## Contexte

Sur une boucle longue ou après une reprise, l'agent ne garde le fil de ses étapes et des
pièges rencontrés que par l'historique et le résumé `<compaction>`. Un petit modèle local
(Qwen 35B-A3B) s'y perd : il refait une étape, oublie un chemin de fichier ou une décision.
Le propriétaire, lui, ne voit que la liste des dernières actions.

## Décision

1. **Outil `plan`** (`core/plan.py`, catégorie `lecture`, sans effet de bord) : `etapes`
   remplace tout le plan (`titre`, `statut` parmi `a_faire`, `en_cours`, `fait`), `memo`
   remplace tout le mémo ; un champ omis reste tel quel. Bornes : 12 étapes de 120
   caractères, mémo de 800 caractères. Un dépassement est coupé et signalé dans le résultat
   plutôt que refusé (un petit modèle se reprend mal après un refus) ; un statut inconnu est
   une erreur d'outil ordinaire, l'ancien plan reste.
2. **État de la boucle** : la boucle garde `plan` et `memo` dans `_Etat`, donc dans chaque
   point de reprise, après chaque appel réussi de l'outil (ou rejoué après une panne).
   Le coût par point reste négligeable devant l'historique (ADR 0079 : 2 points par boucle).
3. **Réinjection en fin de contexte, hors historique** : à chaque appel du modèle, la
   boucle ajoute à la fin des messages envoyés un message `<plan_de_travail>` (plan coché et
   mémo), sans l'ajouter à `etat.messages`. Il n'est donc ni compacté, ni dupliqué, et
   survit à une compaction totale comme à un redémarrage.
4. **Suivi en direct** : `vues.suivi_carte` rend `plan` (`etapes`, `memo`) de la dernière
   boucle de la carte, rejoué depuis ses appels `plan` réussis du journal d'actions, sans
   relire le point de reprise. La conversation l'affiche (« Plan de l'agent (1 sur 3
   faites) », liste ordonnée avec le statut en texte, mémo), ouvert tant que la tâche tourne.
5. **Consignes « guidées »** (ADR 0075) : l'étape « écris un plan » renvoie à l'outil `plan`.

## Écart avec l'issue

L'issue proposait de réinjecter le plan juste après le bloc carte. Placé là, chaque mise à
jour du plan changerait le début du contexte et obligerait llama.cpp à recalculer tout ce
qui suit (cache de préfixe perdu, coûteux sur un petit serveur ; c'est la même raison qui a
fait reporter l'issue #134). En fin de contexte, seul le bloc lui-même est recalculé, et le
modèle le lit juste avant de répondre, là où il porte le plus.

## Conséquences

- Les sous-agents ont leur propre plan (leur boucle a son état) ; il n'est pas remonté.
- Une nouvelle boucle sur la même carte (escalade, nouvelle tentative) repart d'un plan vide :
  le motif du refus et l'historique de la carte suffisent à la replanifier.
- Un projet qui restreint ses outils (`outils_autorises`) doit y ajouter `plan` pour l'avoir.
