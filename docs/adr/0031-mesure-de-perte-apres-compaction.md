# ADR 0031 : mesure de la perte après compaction

- Statut : proposée
- Date : 2026-12-09

## Contexte

La compaction (ADR 0017) retire, résume ou tronque le contexte de travail. Le risque R-06 des
spécifications techniques est qu'elle perde une information utile ; la parade prévue est
l'archive avec l'outil `rappel` et une mesure de la perte dans le harnais d'évaluation
(EF-QUA-06, 13.1 « perte après compaction »). La mesure doit pouvoir tourner gratuitement en
intégration continue et, à la demande, avec les vrais modèles.

## Décision

1. **Jeu de scénarios YAML** (`evals/compaction/scenarios-estran.yaml`) : chaque scénario
   donne une carte, des tours (raisonnement, appels d'outils avec leurs résultats, messages
   du propriétaire) et des questions avec leurs réponses attendues. Le contexte est
   construit exactement comme le fait la boucle (consignes, bloc carte, appels suivis de
   leurs résultats). Les faits sont dispersés : vieux résultats d'outils, messages du
   propriétaire, derniers tours.
2. **Compaction réelle** : `estran.core.compaction.Compaction`, avec un seuil forcé à
   `ratio_cible` (50 %) de la taille du scénario et les surcharges du jeu (`compaction:`).
3. **Trois mesures** (`estran.modules.evaluation`) :
   - *rétention dans le contexte* : part des faits présents avant, encore lisibles après ;
   - *rétention avec rappel* : part de ces faits lisibles ou retrouvables dans l'archive que
     le contexte compacté référence, références imbriquées comprises (une troncature peut
     archiver un résultat déjà micro-compacté). EF-CMP-08 exige 100 % ;
   - avec un modèle, *exactitude* des réponses aux questions avant et après compaction ; la
     **perte** est leur différence. Le modèle reçoit le contexte rendu en texte (certains
     fournisseurs refusent des appels d'outils bruts sans leurs définitions), à température
     nulle ; une réponse est juste si elle contient l'une des valeurs attendues (sans casse,
     accents ni espaces multiples).
4. **Seuils** dans le jeu : `perte_max` (15 %), `retention_min` (30 %). Le rapport échoue si
   le rappel n'est pas intégral, si la rétention est sous le minimum ou si la perte dépasse
   le maximum ; `estran compaction evaluer` rend alors le code 1 (`--json` pour le détail).
5. **Sans modèle** (`--sans-modele`, et les tests) : micro-compaction et troncature de
   secours seulement, aucune mesure d'exactitude, aucun coût. Avec modèles : rôle
   `compaction` pour compacter, niveau `--niveau` (standard) pour répondre.

## Conséquences

- Premier résultat sans modèle sur le jeu de référence : 64 % de réduction, 35 % des faits
  encore dans le contexte, 100 % retrouvables par rappel. La troncature seule fait sortir
  du contexte les messages du propriétaire anciens (contraintes « ne prends pas 9090 ») :
  ils restent dans l'archive, mais l'agent doit penser à les rappeler. La compaction par
  modèle a pour consigne de les garder ; la mesure avec modèles dira si elle y parvient.
- Un changement de modèle de compaction ou de consigne se juge désormais sur un chiffre.
- La mesure avec modèles n'est pas lancée en CI (coût) ; elle l'est à la main, ou par la
  campagne d'évaluation du lot 7.
