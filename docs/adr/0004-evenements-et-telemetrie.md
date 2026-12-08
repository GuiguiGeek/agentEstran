# ADR 0004 : événements et télémétrie

- Statut : proposée
- Date : 2026-12-08

## Contexte

Les spécifications demandent que chaque opération émette un span par un décorateur commun,
sans code dans les implémentations (ET-CTR-04), des spans nommés `<module>.<opération>` avec
les attributs agent, projet, carte, boucle, tour et les conventions GenAI d'OpenTelemetry
pour les modèles (ET-OBS-01), une file mémoire bornée vidée par lots qui échantillonne au
lieu de bloquer (ET-OBS-02), et une base `telemetrie.db` avec agrégats et rétention
(ET-OBS-03, EF-MON-04). L'émission ne doit jamais ralentir la boucle (EF-MON-03). Tout doit
tourner sur Raspberry Pi et rester gratuit.

## Décision

1. **Pas de SDK OpenTelemetry au lot 1.** Le noyau a ses propres spans, très légers, mais au
   format OpenTelemetry : identifiants de trace (16 octets) et de span (8 octets) en
   hexadécimal, noms `<module>.<opération>`, attributs GenAI (`gen_ai.request.model`,
   `gen_ai.usage.input_tokens`…). L'exportateur OTLP optionnel (ET-OBS-04, lot 5) n'aura
   qu'à traduire. On évite ainsi une dépendance lourde et son coût au démarrage sur le Pi.
   Le coût n'ayant pas de convention, il est noté `estran.cout`.
2. **Imbrication par `contextvars`** : un span ouvert pendant un autre en devient l'enfant,
   à travers les `await` et dans les tâches asyncio créées dessous. `contexte(...)` pose les
   attributs communs (agent, projet, carte, boucle, tour).
3. **Trois façons d'émettre** (`estran.core.evenements`) : `instrumenter(objet, Contrat)`
   enveloppe une implémentation dans un mandataire qui trace chaque opération du contrat
   (le superviseur l'appliquera aux modules chargés, étape 1.6) ; le décorateur `@tracer` ;
   `span(...)` et `signaler(...)` pour la boucle.
4. **Bus du processus** : `BusEvenements` masque les secrets (filtre commun
   `estran.core.masquage`, ET-SEC-02) puis remet l'événement à chaque puits. Une exception
   de puits est comptée et avalée : la télémétrie ne fait jamais tomber l'opération.
5. **Puits SQLite** (`estran.modules.telemetrie`, point d'entrée `telemetrie.sqlite`) :
   `recevoir` ne fait que déposer dans une `queue.Queue` bornée. Au-delà de 80 % de
   remplissage, un span ordinaire sur 10 est gardé (erreurs et racines de trace toujours
   gardées) ; file pleine, le span est écarté. Les écartés sont comptés dans l'agrégat
   `telemetrie.spans_ecartes`. Un **fil d'exécution dédié** (pas asyncio : SQLite bloque)
   vide la file par lots d'au plus 500, toutes les secondes ou dès qu'un lot est plein.
6. **`telemetrie.db` unique** à la racine des données, troisième suite de migrations
   Alembic. Table `span` (attributs de contexte en colonnes pour filtrer, le reste en JSON
   canonique) et table `metrique` (agrégats par minute et par jour, cumulés à chaque lot par
   `INSERT … ON CONFLICT DO UPDATE`). Ces tables n'ont pas les colonnes communes (ULID,
   `modifie_le`) et ne sont pas exportées dans le dépôt d'état Git : volume trop grand.
7. **Rétention** paramétrable dans `estran.yaml` (`telemetrie:`) : 30 jours de spans et
   d'agrégats par minute, 365 jours d'agrégats par jour ; purge toutes les heures.

## Conséquences

- `PuitsEvenements` passe en 0.2.0 et `Evenement` gagne `id_span`, un statut typé
  (`ok`, `erreur`, `annule`) et `duree_ms`.
- Les appels de modèles émettent déjà `modeles.appel` et, pour chaque essai,
  `modeles.generer` avec les attributs GenAI.
- Restent pour plus tard : stockage des contenus par référence (ET-OBS-06), export OTLP
  (ET-OBS-04), métriques machine (ET-OBS-05), diffusion WebSocket (ET-OBS-07).
- Plusieurs processus écrivent dans la même `telemetrie.db` : le WAL et l'attente de verrou
  de 5 s suffisent pour 3 à 5 agents écrivant un lot par seconde. Si ce n'est plus le cas,
  on passera à une base par agent sans changer le contrat.
