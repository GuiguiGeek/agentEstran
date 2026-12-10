# ADR 0046 : niveaux de routage paramétrables et recette étendue à tous les lots

- Statut : proposée
- Date : 2026-12-10

## Contexte

Le lot 7 consolide Estran. La matrice de traçabilité (`evals/tracabilite.py`, ET-QUA-06) ne
contrôlait que le lot 1 : 27 exigences DOIT des autres lots n'avaient aucun test qui les cite.
La plupart étaient tenues sans que le test le dise ; quelques-unes ne l'étaient pas. La plus
structurante : EF-ROUT-01 veut que le nombre et le nom des niveaux soient paramétrables, alors
que l'ADR 0022 avait gardé l'énumération fixe `leger`, `standard`, `expert`.

## Décision

1. **Les niveaux sont ceux de `roles.yaml`**, dans l'ordre du fichier, du plus léger au plus
   fort : `niveaux:` accepte n'importe quels noms (minuscules, chiffres, `_`) et au moins un
   niveau. Un niveau se manipule partout comme une chaîne ; l'énumération `Niveau` ne sert
   plus qu'aux valeurs par défaut. Le registre refuse un niveau inconnu
   (`ErreurConfiguration`), et une surcharge d'agent ne peut viser qu'un niveau existant.
2. **`routage.yaml` ne fait que citer ces niveaux** : règles, forçages et
   `niveau_par_defaut` sont vérifiés contre `roles.yaml` au démarrage de l'agent et à chaque
   rechargement (`exiger_niveaux`) ; une erreur laisse l'ancienne configuration active. Une
   nouvelle clé `descriptions` décrit chaque niveau au modèle de classement, dont les
   consignes sont construites à partir des niveaux configurés.
3. **Escalade et kanban suivent le même ordre** : le routeur relit les niveaux à chaque
   décision, le kanban reçoit l'ordre au démarrage et au rechargement (`definir_niveaux`).
4. **La recette couvre tous les lots** : `tests/recette/test_tracabilite.py` exige qu'aucune
   exigence DOIT ne soit sans test hors de la liste `ECARTS`, chaque écart y étant rattaché à
   la pull request du lot 7 qui le fermera. La liste doit être vide à la fin du lot.
5. **Confidentialité vérifiée par le code** (EF-QUA-04) : un test recense, module par module,
   tout import capable d'ouvrir une connexion réseau et le service qu'il joint ; un nouvel
   accès réseau fait échouer le test tant qu'il n'est pas justifié.

## Conséquences

- Les contrats ne changent pas de version : `Niveau` reste une `StrEnum`, donc une chaîne, et
  les appels existants (`Niveau.STANDARD`) restent valides. `DecisionRoutage.niveau` est
  désormais une `str`.
- Les schémas publiés de `roles.yaml`, `routage.yaml`, `agents.yaml` et `proactif.yaml` sont
  régénérés.
- Une carte classée dans un niveau qui a disparu de `roles.yaml` est reclassée à son prochain
  passage : le routeur ignore un niveau inconnu, comme un mot-clé `#niveau:` inconnu.
