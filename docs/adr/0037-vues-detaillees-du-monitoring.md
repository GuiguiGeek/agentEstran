# ADR 0037 : vues détaillées du monitoring

- Statut : proposée
- Date : 2026-12-09

## Contexte

La deuxième partie du lot 5 doit livrer la carte des composants (EF-VIS-01, ET-OBS-08,
ET-UI-03), la chronologie et le détail d'une boucle (EF-VIS-02, 03, ET-UI-04, 05), les vues
Contexte, Routage, Mémoire, RAG, Kanban et Inter-agents (EF-VIS-04, 06 à 10), des filtres
communs (EF-TDB-03), la trace d'un élément au clic (EF-TDB-04) et le reçu de chaque carte
terminée (EF-TDB-06). Toutes les données existent déjà : spans et agrégats dans
`telemetrie.db`, curateur, kanban et boucles dans l'`agent.db` de chaque agent, messages dans
`commun.db`. Rien ne doit alourdir la boucle ni les agents (cible Raspberry Pi).

## Décision

1. **Lectures seules, sans nouvelle table ni migration** (`estran/api/vues.py`) : connexions
   SQLite `mode=ro` ouvertes à la demande, une base absente donne une vue vide. Routes
   `GET /api/vues/{carte,chronologie,contexte,routage,memoire,rag,kanban,inter-agents}`,
   `GET /api/traces/{id}` et `GET /api/agents/{agent}/cartes/{id}/recus`, toutes filtrables
   par `minutes`, `agent`, `projet`, `carte`, `module`.
2. **État des modules déduit des spans** (ET-OBS-08) : par (agent, module), dernier span en
   erreur → « erreur », émis depuis moins de 60 s → « actif », sinon « inactif » ; les flux
   sont les liens parent → enfant entre deux modules d'une même trace. Pas de battement par
   module en plus : chaque opération en est un, et le battement des agents existe déjà.
3. **Deux attributs ajoutés** pour les vues : `boucle.tour.tokens_contexte` (taille du
   contexte envoyé) ; le routage se lit dans `boucle.routage`, `routage.escalade` et le
   `statut_boucle` de `boucle.executer`, le RAG dans `rag.rechercher` (`candidats_<niveau>`)
   et `rag.indexer`, la compaction dans `compaction.journal`.
4. **Kanban sans historique des transitions** : le diagramme de flux cumulé ne trace que
   « créées » et « terminées » (dates de création et de dernière modification), le temps de
   cycle va de la première boucle à la dernière modification. Un vrai flux par état
   demandera une table d'historique, à décider avec le lot 7.
5. **Interface** : une page « Observation » chargée à la demande, sous-navigation par vue
   (`#/observation/<vue>`, `#/observation/trace/<id>`), filtres gardés pour la session de
   l'onglet.
   - Graphes (carte des composants, inter-agents) en **SVG** : chaque nœud est un lien
     focusable dont le nom commence par son texte visible et donne l'état en clair ; l'état
     se lit aussi à la forme du contour (épais, pointillé, double) ; épaisseur des liens selon
     le débit ; mouvement du flux coupé par « réduire les animations » et bouton de pause
     (EF-ACC-07). Un nœud ouvre la chronologie filtrée sur son module.
   - Chronologie sur **canvas** (couloirs par agent et module) doublée d'une **liste
     virtualisée** navigable au clavier (lignes de hauteur fixe, seules les lignes visibles
     sont rendues, `aria-rowcount` et `aria-rowindex`) ; au-delà de 10 000 spans, les plus
     récents sont gardés et l'écran le dit (ET-UI-05).
   - Cascade d'une trace en arbre de `<details>` natifs avec barres de position et tous les
     attributs, déjà masqués à l'entrée du bus (ET-SEC-02). Elle est en HTML et non en canvas
     (écart assumé à ET-UI-04) : une trace compte quelques centaines de spans au plus, et le
     HTML donne gratuitement le dépliage au clavier.
   - Autres vues avec le composant `Graphique` de l'ADR 0034 (description et tableau des
     données) ; reçu d'une carte terminée dans une fenêtre modale depuis le kanban.
6. **SSE gardé** plutôt que WebSocket (ET-OBS-07) : les vues détaillées se rechargent toutes
   les 15 s et sur changement de filtre ; le flux SSE existant suffit au direct et traverse
   les mandataires sans réglage.

## Conséquences

- Aucune écriture et aucune migration : la partie 2 ne touche pas aux bases, et les vues
  marchent sans superviseur (`estran interface`).
- La finesse de la carte dépend de la télémétrie : un module qui n'émet rien n'y figure pas,
  et l'échantillonnage sous charge (ET-OBS-02) allège les comptes, jamais les erreurs.
- La cascade en HTML et le flux cumulé simplifié sont à revoir si l'usage le demande.
