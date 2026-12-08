# ADR 0001 : structure du dépôt et socle Python

- Statut : proposée
- Date : 2026-12-08

## Contexte

Les spécifications techniques (sections 3, 4 et 5.3) fixent un monorepo, un cœur Python 3.12
asynchrone géré par uv, des contrats de modules versionnés et un noyau qui ne dépend d'aucune
implémentation.

## Décision

1. **Disposition `src/`.** Le code Python vit dans `src/estran/` avec les sous-paquets `core`,
   `interfaces`, `modules` et `api`. Les dossiers non Python (`ui/`, `desktop/`, `config/`,
   `evals/`, `docs/`) restent à la racine, comme dans l'arborescence de la section 5.3. La
   disposition `src/` évite d'importer par erreur le code non installé pendant les tests.
2. **Contrats = `typing.Protocol`.** Chaque contrat est un protocole `runtime_checkable`
   décoré par `@contrat(nom, version)`, qui l'inscrit dans un registre. Les données échangées
   sont des modèles Pydantic (ET-CTR-05).
3. **Plugins par points d'entrée.** Les implémentations, y compris celles livrées avec Estran,
   sont déclarées dans le groupe `estran.modules` et annoncent les versions de contrats
   implémentées dans `__contrats_implementes__`. Le chargeur refuse une version majeure
   différente ou une mineure inférieure.
4. **Configuration.** `estran.yaml` est validé par Pydantic avec refus des clés inconnues ;
   surcharge `ESTRAN_<CHEMIN>` avec `__` comme séparateur de niveaux ; `.env` chargé en
   développement sans écraser l'environnement réel. Le schéma JSON est publié dans
   `config/schemas/` et un test vérifie qu'il est à jour.
5. **Outillage.** uv (verrouillage), ruff (lint et format), mypy strict, pytest.

## Conséquences

- Le sens des dépendances est vérifié par `tests/architecture/`.
- Les signatures des contrats sont en version `0.1.0` : elles pourront changer librement
  pendant les lots 1 et 2, puis passeront en `1.0.0` à la stabilisation.
