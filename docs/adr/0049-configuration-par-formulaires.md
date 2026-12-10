# ADR 0049 : configuration par formulaires

- Statut : proposée
- Date : 2026-12-10

## Contexte

EF-GUI-03 demande que toute la configuration (agents, registre de modèles, rôles, budgets,
règles d'approbation, outils, sources, canaux, alertes) soit modifiable par formulaires, avec
validation en direct et aide contextuelle. Chaque fichier de `config/` a déjà un modèle
Pydantic strict qui le valide et dont on tire le schéma JSON publié dans `config/schemas/`.
Les fichiers livrés sont aussi leur documentation : leurs commentaires expliquent chaque
clé. Une dépendance de plus pour l'édition YAML avec commentaires (ruamel.yaml) n'a pas été
retenue.

## Décision

1. **Un formulaire générique, dessiné par le schéma** : `GET /api/configuration/{nom}` rend
   le schéma du modèle, la valeur du fichier et l'aide ; l'interface
   (`FormulaireSchema`) en tire champs texte, nombres, cases, listes de choix, listes
   d'éléments et dictionnaires (ajouter ou retirer une entrée). Une union que le formulaire
   ne sait pas dessiner se saisit en JSON. Douze fichiers : agents, modeles, roles, routage,
   budgets, politique, outils, sources, estran (installation et canaux), alertes,
   planification, proactif. `interface.yaml` garde sa page « Apparence ».
2. **Validation en direct par le modèle lui-même** : chaque modification part, 300 ms après
   la dernière frappe, vers `POST /api/configuration/{nom}/valider`. Les erreurs Pydantic,
   en français (`yaml_source._en_francais`), reviennent avec leur chemin et s'affichent sous
   le champ (`aria-invalid`), avec un résumé annoncé. `routage.yaml` est aussi confronté aux
   niveaux de `roles.yaml`. Enregistrer reste impossible tant qu'une erreur demeure ; le
   serveur revalide de toute façon.
3. **Aide contextuelle** : d'abord les commentaires du fichier au-dessus de la clé et en fin
   de ligne, sinon les commentaires `#:` du champ dans le code du modèle, plus la valeur par
   défaut et le nom de la clé.
4. **Réécriture qui garde les commentaires, sans dépendance** (`core/yaml_ecriture.py`) :
   les commentaires du texte d'origine sont rattachés à la clé qui les suit, les
   commentaires de fin de ligne à leur clé (alignement conservé), le texte source d'une
   valeur inchangée est réutilisé tel quel (guillemets, `{ a: 1 }`). Sur les fichiers
   livrés, réécrire sans changement redonne le même texte, à une liste en ligne près. Si le
   texte produit ne se relit pas à l'identique, l'écriture retombe sur `yaml.safe_dump`.
5. **Versions précédentes** : avant chaque écriture, l'ancien fichier part dans
   `config/.precedent/<nom>-<horodatage>.yaml` (dix gardées par fichier) ; les points de
   sauvegarde gardent l'historique complet.
6. **Prise d'effet** : les fichiers relus à chaud le sont par le superviseur ;
   `estran.yaml` demande un redémarrage, ce que l'interface dit après l'enregistrement.

## Conséquences

- Une modification de configuration depuis l'interface a le même pouvoir que l'édition du
  fichier (outils, serveurs MCP, règles d'approbation) : l'API exige la session du
  propriétaire (ADR 0038), l'en-tête `X-Estran` et n'écoute qu'en local par défaut.
- Aucun secret ne se saisit dans ces formulaires : la configuration ne porte que des noms de
  secrets du coffre (ADR 0041).
- Un profil d'agent écrit dans `agents.d/` n'apparaît pas dans le formulaire d'`agents.yaml`
  (il se gère par la création d'agent, ADR 0036).
