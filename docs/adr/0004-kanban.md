# ADR 0004 : kanban, machine d'états et verrous

- Statut : proposée
- Date : 2026-12-08

## Contexte

Le kanban est la source de vérité du travail d'un agent (EF-KAN-01). Les spécifications
fonctionnelles (section 3 et 4.2) fixent sept états et le cycle de vie d'une carte ; les
spécifications techniques demandent une machine d'états contrôlée, un graphe de dépendances
acyclique vérifié à l'insertion et une prise de verrou atomique avec bail renouvelé
(ET-BUS-07). Plusieurs processus peuvent écrire dans la même base (agent, interface,
superviseur, et au lot 6 le kanban partagé).

## Décision

1. **Règles pures dans le noyau** (`estran.core.kanban`) : table des transitions par acteur
   (agent ou propriétaire), détection de cycle, escalade, mode de validation par défaut. Elles
   se testent sans base et servent aussi à l'interface (lot 1.8) pour griser les actions.
2. **Implémentation SQLite** dans `estran.modules.kanban` (point d'entrée `kanban.sqlite`),
   contrat `Kanban` passé en 0.2.0.
3. **Transitions dédiées** : « À faire → En cours » passe uniquement par `prendre_prochaine`
   (verrou et dépendances terminées, EF-KAN-07) ; « En validation → Terminé » et l'escalade
   passent uniquement par `conclure_validation` (verdict obligatoire, EF-KAN-06).
4. **Escalade** : un échec de validation compte une escalade et monte d'un niveau (ordre des
   niveaux configurable) ; au-delà du plafond (2 par défaut), la carte passe « Bloqué ». Quand
   le propriétaire débloque, le compteur repart à zéro.
5. **Concurrence** : transactions `BEGIN IMMEDIATE` (les écrivains passent un par un, ce qui
   rend atomiques la vérification d'acyclicité et la prise de carte), et chaque écriture est
   une mise à jour conditionnelle sur `revision` ; un écart lève `ConflitConcurrent`
   (erreur temporaire : relire et réessayer).
6. **Verrou à bail** (`verrou_agent`, `verrou_echeance`) : un agent n'agit que sur une carte
   dont il tient un bail valide ; le propriétaire agit toujours. Les états « À faire »,
   « En attente d'approbation », « Bloqué » et les états finaux libèrent le verrou. Une carte
   « En cours » ou « En validation » dont le bail a expiré est reprise en priorité (CU-12).
7. **Priorité** : 1 est la plus haute ; à priorité égale, le rang choisi par le propriétaire,
   puis l'ancienneté. Une nouvelle carte prend le dernier rang.
8. **Projet** désigné par son nom dans le contrat, créé à la première carte.
9. Migration `0002` de `agent.db` : colonnes `auteur`, `agent`, `rang`, `motif`, index des
   dépendances ; `version_schema` passe à 2 ; le mode « auto » devient « auto_evaluation ».

## Conséquences

- La boucle (1.5) prend ses cartes par l'`Ordonnanceur`, renouvelle le bail pendant les longues
  boucles et produit le reçu à la clôture (EF-KAN-08).
- Le contrôle du budget disponible à la sélection arrive avec les budgets (lot 4).
- `BEGIN IMMEDIATE` sérialise aussi les lectures du kanban : sans effet sensible à l'échelle
  d'un agent, à remesurer pour le kanban partagé du lot 6.
