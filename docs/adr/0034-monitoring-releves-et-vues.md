# ADR 0034 : monitoring, relevés de la machine et vues graphiques

- Statut : proposée
- Date : 2026-12-09

## Contexte

Le lot 5 doit rendre visible ce que font Estran et sa machine : vues « Coûts » (EF-VIS-05) et
« Machine » (EF-VIS-11), tableau de bord en direct (EF-TDB-01, 02, 05), graphiques accessibles
(ET-UI-02, EF-ACC-06), et les suites annoncées des étapes 4.6 et 4.7 : vue des tâches
planifiées et vue des propositions de la recherche proactive. Contraintes : Python,
Windows/Linux/macOS/Raspberry Pi, RGAA, aucun surcoût, rien de bloquant pour le superviseur.
Les spans, leurs agrégats par minute et par jour et leur rétention existent depuis l'étape 1.4
(ADR 0005) ; la consommation des modèles est dans `commun.db` depuis le lot 4 (ADR 0019).

## Décision

1. **Relevés de la machine par psutil (ET-OBS-05).** Nouvelle opération du contrat
   `Plateforme` 0.3.0 : `mesurer_machine(dossier)` (processeur, mémoire, disque qui porte le
   dossier de données, température si le système la donne : `psutil.sensors_temperatures`
   sous Linux, `/sys/class/thermal` en repli sur le Pi ; absente sous Windows et macOS sans
   outil tiers). psutil a des roues pour toutes les cibles, Pi arm64 compris ; il est libre
   (BSD) et sans service à installer.
2. **`ReleveurMachine` dans le superviseur**, toutes les `telemetrie.machine_intervalle_s`
   (10 s, `null` coupe), dans un fil. Table `mesure_machine` de `telemetrie.db` (migration
   télémétrie `0002`), purgée avec la rétention des spans détaillés (30 jours). Le dernier
   relevé reste en mémoire pour les alertes (ADR 0035). Un relevé raté est compté et
   journalisé, jamais propagé.
3. **API en lecture seule, agrégée côté base.** `GET /api/machine?minutes=` regroupe les
   relevés en 360 points au plus (moyenne, maximum pour le disque et la température) ;
   `GET /api/couts?jours=` donne les dépenses par jour UTC et par modèle, les totaux par
   modèle, agent et projet, et, quand l'API tourne dans le superviseur, l'état de chaque
   plafond de `budgets.yaml` ; `GET /api/propositions` liste les cartes « Bloqué » au motif
   `[proposition]` de tous les agents avec le titre de leur rapport (accepter et refuser
   réutilisent la transition du kanban : « À faire » ou « Annulé »). Les vues lisent SQLite
   en `mode=ro` : aucune gêne pour les écrivains. Le flux SSE ajoute un événement `alertes`.
4. **Graphiques Apache ECharts (ET-UI-02).** Rendu SVG, modules importés un à un, chargés à
   la demande avec les seules pages qui en ont (le tableau de bord n'en a pas : ses jauges
   sont des `<meter>`). Chaque graphique est une figure titrée ; le dessin est une image
   décrite par une phrase de synthèse (`role="img"`), le SVG d'ECharts étant masqué aux
   technologies d'assistance ; un bouton « Voir les données » (`aria-expanded`) affiche un
   tableau HTML des mêmes valeurs. Couleurs prises dans les jetons du thème, recalculées au
   changement de thème ou de schéma ; motifs (decal) en plus des couleurs pour ne jamais
   dépendre de la couleur seule ; animations coupées si l'utilisateur les réduit (système ou
   réglage d'Estran). ECharts est sous licence Apache 2.0, comme Estran.
5. **Six pages de plus** : Tableau de bord (alertes, agents, coûts du jour et budgets,
   machine, propositions et prochaines tâches, avec un lien vers chaque vue, rafraîchi toutes
   les 10 s et à chaque alerte), Propositions, Tâches planifiées (avec déclenchement manuel),
   Alertes, Coûts, Machine. Toutes passent axe-core sur chaque thème livré et l'affichage à
   320 px (EF-ACC-08).

## Conséquences

- Écart EF-ACC-06 de la recette du lot 1 fermé (test `ui/e2e/monitoring.spec.ts`).
- La page d'accueil reste « Agents » (`#/`) pour ne pas casser les liens existants ; le
  tableau de bord est en tête de la navigation.
- Le morceau d'ECharts pèse environ 560 ko (190 ko compressés), servi en local.
- Reportés à la deuxième partie du lot 5 : carte des composants (EF-VIS-01, ET-UI-03),
  chronologie et détail de boucle (EF-VIS-02, 03, ET-UI-04), vues Contexte, Routage, Mémoire,
  RAG, Kanban, Inter-agents (EF-VIS-04, 06 à 10), filtres communs et trace détaillée au clic
  (EF-TDB-03, 04), reçu des cartes (EF-TDB-06), authentification (EF-TDB-07), WebSocket
  filtré (ET-OBS-07) et export OTLP (EF-MON-05).
