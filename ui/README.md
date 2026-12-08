# Interface web

Application monopage en TypeScript, React, composants React Aria et graphiques Apache ECharts,
servie par l'API locale (ET-UI-01). La même application est affichée par la fenêtre Tauri et
par un navigateur.

À créer au lot 1 (interface minimale accessible), enrichie au lot 5. Exigences clés : RGAA 4.1.2
puis RGAA 5, tests axe-core en intégration continue sur chaque écran et chaque thème (ET-ACC-02),
jetons de thème compilés en propriétés CSS (ET-THM-02).

Les thèmes sont déjà prêts côté cœur : `uv run estran theme compiler` produit les propriétés
`--estran-*` que les composants consomment (voir [docs/themes](../docs/themes/README.md)).
