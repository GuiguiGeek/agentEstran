# ADR 0056 : prototype d'objet non gelé dans la fenêtre de bureau

- Statut : proposée
- Date : 2026-12-10

## Contexte

Sous Windows, dans l'application de bureau, les pages Coûts, Machine et Observation
plantaient (ADR 0053, constat 2). La page « Débogage » a enfin donné l'erreur exacte :

```
TypeError: Cannot assign to read only property 'constructor' of object '#<Object>'
    at uv (assets/Graphique-….js)
```

`tauri.conf.json` activait `app.security.freezePrototype`. Tauri injecte alors
`Object.freeze(Object.prototype)` dans chaque page de la fenêtre, y compris l'interface web
du cœur servie sur `http://localhost:<port>/`. ECharts et ZRender sont compilés avec
l'aide `__extends` de `tslib`, qui fait `this.constructor = d` sur un objet neuf. Quand
`Object.prototype` est gelé, sa propriété `constructor` est non modifiable et, en mode
strict, l'affectation sur l'objet qui en hérite lève cette erreur (« override mistake » de
JavaScript). Le morceau `Graphique` échoue dès son évaluation, donc toute page à graphique.

Ce n'était pas propre à Windows : l'erreur se reproduit à l'identique sous Linux avec
Chromium dès qu'on gèle `Object.prototype` avant le chargement (même fichier, même ligne,
même colonne que sur la capture). Dans un navigateur ordinaire, rien n'est gelé, d'où
l'absence de reproduction lors du premier essai.

## Décision

`freezePrototype` passe à `false`.

Ce réglage protège le pont IPC de Tauri contre la pollution de prototype. Ici :

- l'interface web du cœur n'a aucune permission (capacité `pages-locales`, ADR 0044) :
  elle ne peut appeler aucune commande de l'application ;
- les pages livrées avec l'application (chargement, mises à jour, désinstallation) sont
  de petits scripts sans dépendance, sous une CSP `script-src 'self'`.

La perte est donc faible, alors que geler le prototype casse des bibliothèques courantes
(tout code compilé par TypeScript ou Babel en ES5 avec héritage de classes).

Un test (`tests/unitaires/test_configuration_bureau.py`) vérifie que le réglage reste
désactivé, avec la raison dans son message.

## Conséquences

- Coûts, Machine et Observation s'affichent dans la fenêtre de bureau sur toutes les
  plateformes.
- Rejeté : corriger `tslib` par un alias Vite ou une réécriture du morceau. Fragile (toute
  autre dépendance peut avoir le même motif) et à refaire à chaque mise à jour d'ECharts.
- Rejeté : geler seulement pour les pages livrées. Tauri applique le réglage à toute la
  fenêtre, et la fenêtre principale passe de `chargement.html` à l'interface du cœur.
