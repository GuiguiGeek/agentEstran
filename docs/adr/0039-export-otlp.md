# ADR 0039 : export OTLP vers un outil d'observabilité externe

- Statut : proposée
- Date : 2026-12-09

## Contexte

EF-MON-05 : un export vers un outil d'observabilité externe devrait être possible. La
télémétrie reste locale par défaut (`telemetrie.db`), et le projet ne doit ni coûter ni
alourdir les petites machines. Le superviseur reçoit déjà sur son bus les spans de tous les
agents.

## Décision

1. **OTLP/HTTP en JSON**, le format que lisent sans greffon Jaeger, Grafana Tempo, SigNoz,
   Uptrace et le collecteur OpenTelemetry. Pas du SDK OpenTelemetry ni de protobuf : les
   spans Estran ont déjà des identifiants au format OpenTelemetry, et la traduction tient en
   une fonction ; `httpx`, déjà présent, envoie.
2. **Un puits de plus sur le bus du superviseur** (`PuitsOTLP`), qui reçoit les spans déjà
   masqués (ET-SEC-02) : file bornée, jamais de blocage, lots envoyés à intervalle régulier
   vers `<url>/v1/traces`. Un lot refusé est abandonné et compté, sans reprise ; la panne est
   journalisée une fois, le retour aussi. La base locale reste la référence.
3. **Configuration** `telemetrie.otlp` : `actif` (faux par défaut), `url`, `nom_service`,
   tailles et délais, et `secret_entetes`, nom d'un secret contenant des en-têtes
   `Nom=valeur` séparés par des virgules (jeton d'un service hébergé).
4. Les sous-agents écrivent leur télémétrie directement dans la base locale : leurs spans ne
   sont pas exportés.

## Conséquences

- Brancher Jaeger en local : `docker run -p 16686:16686 -p 4318:4318
  jaegertracing/jaeger`, puis `telemetrie.otlp.actif: true`.
- Pas d'export des métriques ni des journaux pour l'instant ; les agrégats restent dans la
  base locale.
