# ADR 0015 : interface minimale, API locale et polices de lisibilité

- Statut : proposée
- Date : 2026-12-08

## Contexte

L'étape 1.8 doit livrer une première interface : état des agents, kanban et journal, servie
par une API locale (ET-UI-01), bâtie sur des primitives accessibles (ET-ACC-01) et vérifiée
par axe-core sur chaque écran et chaque thème (ET-ACC-02). Le système de thèmes (ADR 0004)
produit déjà les propriétés CSS `--estran-*` ; il manquait les polices de lisibilité
embarquées (ET-THM-06), reportées à cette étape. Le superviseur (ADR 0011) tient l'état des
agents et sait leur transmettre des commandes, sans les exposer.

Contraintes : tout reste gratuit (CI comprise), l'API n'a pas encore d'authentification
(ET-SEC-07, lot 5), et la même application doit plus tard s'afficher dans la fenêtre Tauri.

## Décision

1. **L'API tourne dans le processus du superviseur** (`api.actif`, vrai par défaut) : elle lit
   son état en mémoire et lui passe les commandes (suspendre, reprendre, message), sans
   nouveau canal entre processus. `estran interface` la sert aussi seule, en lecture de
   `superviseur.json`, les commandes répondant alors 503. Un échec de l'interface (port,
   adresse) est journalisé et n'arrête jamais la supervision. Uvicorn ne capte pas les
   signaux dans le superviseur, qui garde son arrêt propre.
2. **Sécurité sans authentification** (ET-SEC-06) : écoute refusée hors de l'interface de
   bouclage ; en-tête `Host` limité aux noms locaux (rebond DNS) ; toute écriture exige
   l'en-tête `X-Estran: 1` et une `Origin` locale (une page tierce ne peut pas l'envoyer sans
   pré-vérification CORS, jamais acceptée) ; politique de sécurité du contenu stricte. Port
   préféré 8765, sinon un port libre (ET-PLT-04), ouvert avant d'être remis à Uvicorn ;
   adresse publiée dans `<racine>/interface.json`.
3. **Lecture directe des bases** : kanban par le contrat `Kanban` (écritures concurrentes
   sûres grâce à `BEGIN IMMEDIATE` et aux révisions, ADR 0006), journal par requête en lecture
   seule sur `telemetrie.db` (déjà masquée, ET-SEC-02). Le propriétaire n'a que les
   transitions que la machine d'états lui permet ; l'API les calcule pour chaque carte.
4. **Actualisation par SSE** (`/api/flux`) plutôt que WebSocket : un seul sens suffit à l'étape
   1.8, le navigateur reconnecte tout seul, et le WebSocket arrivera avec le broker (lot 6).
   Le flux signale les changements d'état, les nouveaux spans et les tableaux modifiés.
5. **Application monopage** en TypeScript, React 19 et `react-aria-components`, construite
   par Vite dans `src/estran/api/statique` (ignoré par Git, livré dans la roue). Navigation par
   fragment (`#/kanban`) : aucune route serveur à maintenir, titre de document par page,
   focus sur le titre après navigation, lien d'évitement. Quatre écrans : Agents, Kanban
   (colonnes par état, création en fenêtre modale, déplacement par menu sans glisser-déposer,
   confirmation avant un état final), Journal (tableau, filtres, actualisation désactivable,
   erreurs annoncées par une région `aria-live` regroupée, ET-ACC-05), Apparence (thème,
   police, taille du texte, contraste, animations, décorations, enregistrés dans
   `interface.yaml`). Aucune valeur de couleur, police ou espacement en dur : tout vient des
   jetons (ET-THM-02).
6. **Tests** : pytest pour l'API (sécurité, kanban, commandes, journal, flux, polices) et le
   superviseur de bout en bout (commandes réelles à un agent) ; Playwright et
   `@axe-core/playwright` (règles WCAG 2.2 A et AA) sur les 4 écrans × chaque thème livré
   (liste lue sur le disque), schémas clair et sombre du système, contraste élevé, les deux
   polices, la fenêtre modale et une liste ouverte, plus des parcours au clavier seul. Un
   serveur de démonstration fournit des données jetables et un superviseur simulé. Nouveau
   travail CI Linux, gratuit.
7. **Polices embarquées** (ET-THM-06) : OpenDyslexic (dyslexie) et Atkinson Hyperlegible
   (basse vision), licence SIL OFL 1.1, sous-ensemble latin WOFF2 repris des paquets
   Fontsource 5.3.1. Luciole (CC BY 4.0) reste la police de référence pour la basse vision,
   mais son site n'était pas joignable depuis l'environnement de développement : ses fichiers
   se déposent dans `src/estran/themes/polices/luciole/`, où ils sont pris en compte sans
   autre changement. D'ici là, la pile `Luciole, Atkinson Hyperlegible` retombe sur Atkinson.
   Les règles `@font-face` sont servies avec la feuille du thème.
8. **Chaîne d'approvisionnement JavaScript** : pnpm avec `minimumReleaseAge` de 7 jours
   (équivalent de `exclude-newer` côté Python), aucun script d'installation exécuté,
   fichier de verrouillage obligatoire en CI.

## Conséquences

- Guillaume pilote ses agents depuis un navigateur dès `estran superviseur`, sans
  installation supplémentaire une fois l'interface construite (Node 22 et pnpm ne servent
  qu'à la construction).
- Ouvrir l'interface au réseau attend l'authentification (lot 5) : c'est volontairement
  refusé au démarrage.
- La fenêtre Tauri (lot 5) affichera la même application à l'adresse de `interface.json`.
- Restent pour plus tard : graphiques ECharts et carte des composants (ET-UI-02, 03, lot 5),
  virtualisation à 10 000 spans (ET-UI-05), éditeur de thème, tests manuels avec NVDA,
  VoiceOver et Orca (ET-ACC-03), audit RGAA complet (lot 7).
