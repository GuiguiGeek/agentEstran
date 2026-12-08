# ADR 0019 : budgets et registres partagés du contrôle

- Statut : proposée
- Date : 2026-12-08

## Contexte

Le lot 4 doit plafonner le coût et les tokens par carte, par jour, par mois, par projet et
par agent (EF-BUD-01), avec le coût calculé par le registre de modèles, cache compris
(EF-BUD-02, déjà fait par l'adaptateur LiteLLM), une alerte à 80 % et l'arrêt des nouvelles
boucles à 100 % (EF-BUD-03), et une confirmation avant de démarrer une carte coûteuse
(EF-BUD-04). Les agents tournent dans des processus séparés (ADR 0011) : un plafond de
l'installation ou d'un projet se calcule sur la consommation de tous. Il faut aussi un endroit
partagé pour les demandes d'approbation (ADR 0020).

## Décision

1. **`commun.db` accueille le contrôle** (migration commune `0002`, `version_schema` commun
   à 2) : `consommation` (un appel de modèle : agent, projet, carte, boucle, modèle, tokens,
   coût), `alerte_budget` (alertes déjà envoyées), `demande_approbation` et
   `journal_controle` (ADR 0020). Les agents y écrivent désormais aussi, en transactions
   `BEGIN IMMEDIATE` courtes (WAL, `busy_timeout`) : la règle « seul le superviseur écrit
   dans commun.db » de l'ADR 0002 est assouplie pour ces tables.
2. **Deux nouveaux contrats** : `RegistreConsommation` 0.1.0 et `RegistreApprobations` 0.1.0,
   implémentés en SQLite dans `estran.modules.controle`.
3. **Comptabilité à la source** : `GenerateurBudgete` enveloppe `AppelModeles` et enregistre
   chaque appel (exécution, validation, contrôle), avec l'agent, le projet, la carte et la
   boucle lus dans le contexte d'événements posé par la boucle.
4. **`budgets.yaml`, relu à chaud** : `seuil_alerte` (0,8), `confirmation_au_dela`, plafond
   `carte` (le champ `budget` d'une carte remplace son coût), plafonds `global`, `agents` et
   `projets` par `jour`, `mois` ou `total`. Jours et mois suivent l'heure locale de la
   machine (pas de base de fuseaux à embarquer sous Windows). Valeurs livrées prudentes :
   2 par carte, 5 par jour, 50 par mois.
5. **Effets** (`GardienBudgets`) :
   - avant de prendre une carte, un plafond global ou de l'agent atteint fait rendre `None`
     à la boucle : le superviseur espace ses recherches jusqu'à la période suivante ;
   - un plafond de projet atteint, au démarrage ou en cours de boucle, bloque la carte avec
     un motif préfixé `[budget]` ; le centre de contrôle (ADR 0021) la remet « À faire »
     quand la période suivante commence ;
   - le plafond de carte bloque la carte, comme au lot 1 ;
   - au seuil puis à 100 %, une alerte par plafond et par période part sur le canal.
6. **Estimation pour EF-BUD-04** : coût moyen des 20 dernières cartes de l'agent. Au-delà du
   seuil, la carte attend une demande de nature `confirmation_budget` ; un refus la bloque.

## Conséquences

- Les plafonds sont justes entre agents et entre processus, au prix d'une écriture par appel
  de modèle dans `commun.db` (négligeable devant l'appel).
- La migration commune `0002` entre en conflit de numéro avec celle de l'étape 1.7 (PR 14) :
  la seconde fusionnée est renumérotée `0003`.
- L'estimation du coût d'une carte reste grossière tant que le routeur (lot 4, ROUT) ne la
  fournit pas ; EF-BUD-05 (coût mensuel des tâches planifiées) viendra avec la planification.
