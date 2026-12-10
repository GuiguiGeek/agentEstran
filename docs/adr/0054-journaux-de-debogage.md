# ADR 0054 : journaux de débogage, niveaux réglables et page « Débogage »

- Statut : proposée
- Date : 2026-12-10

## Contexte

Les premiers essais de l'application de bureau sous Windows ont montré qu'une erreur (écran
vide, message HTTPS, action trop fréquente) ne laissait presque aucune trace exploitable :

- seuls le superviseur et quelques modules écrivaient un journal Python, au niveau INFO fixe,
  dans `superviseur.log` ; les agents, la passerelle des modèles et l'interface lancée seule
  n'écrivaient rien de consultable ;
- la page « Journal » montre les spans (opérations instrumentées, ADR 0005), pas les
  messages de diagnostic, ni les erreurs JavaScript de l'interface ;
- l'application de bureau ne journalisait pas ses propres décisions (lancement, relance,
  plantage du cœur), et la sortie brute du cœur restait hors du dossier de données.

Guillaume demande des niveaux de journal (DEBUG, INFO, WARN, ERROR et d'autres si utile),
réglables, et une vue de débogage avancée qui filtre ce qui se passe.

## Décision

1. **Niveaux.** `TRACE` (5) s'ajoute à `DEBUG`, `INFO`, `WARNING` (alias `WARN`), `ERROR`
   et `CRITICAL` (alias `FATAL`). Nouvelle section `journal` d'`estran.yaml` : niveau
   global, niveaux par composant (nom de journal Python, préfixe compris), console,
   fichiers tournants, copie en base, rétention. Les bibliothèques bavardes (LiteLLM, httpx,
   uvicorn, alembic…) restent à WARNING sauf réglage explicite.
2. **Une journalisation par processus** (`estran.modules.telemetrie.journal`) : superviseur,
   agents, sous-agents, passerelle et interface seule appellent
   `configurer_journalisation`. Chaque entrée porte le processus, le PID, l'agent, le projet,
   la carte et la trace en cours (`trace_courante()`), ce qui relie un message à la cascade
   de spans qui l'entoure. Messages, piles et attributs sont masqués (ET-SEC-02).
3. **Trois destinations**, chacune désactivable :
   - la console (sortie d'erreur) ; elle est coupée pour les agents et la passerelle quand
     fichier ou base sont actifs, puisque le superviseur relaie déjà leur sortie d'erreur ;
   - un fichier texte tournant par processus, `<données>/journaux/<processus>.log`
     (5 × 5 Mo par défaut), lisible même quand rien ne démarre ; `superviseur.log` y
     déménage ;
   - la table `journal` de `telemetrie.db` (migration télémétrie 0003), écrite par une file
     bornée et un fil dédié, comme le puits des spans : jamais de blocage, entrées écartées
     si la file déborde, gestionnaire coupé si la base n'est pas migrée. Chaque processus
     écrit lui-même (SQLite en WAL, attente de verrou de 5 s) ; seul le superviseur purge
     au-delà de `retention_jours` (14 par défaut).
4. **Niveaux à chaud.** `<données>/journaux/niveaux.json` contient des surcharges
   (composant, niveau, échéance) écrites par l'interface ou `estran journaux niveau`.
   Chaque processus le relit toutes les 3 s. Une surcharge expire par défaut au bout de
   `duree_surcharge_min` (60 min) : un DEBUG oublié ne remplit pas le disque.
5. **Exceptions non rattrapées** (processus et fils) et avertissements Python passent par
   le journal (CRITICAL / WARNING) avant le comportement habituel ; uvicorn n'installe plus
   sa propre configuration et remonte au même endroit.
6. **API et interface.** Routes `/api/debogage/*` (lecture seule sauf niveaux) : entrées
   filtrables (niveaux, composant par préfixe, processus, agent, carte, trace, texte,
   période), pagination par instant, suivi par `apres`, spans mêlés sur demande (erreur =
   ERROR, annulé = WARNING, réussi = DEBUG), résumé par niveau, niveaux, fichiers de
   `journaux/` lus par la fin, export JSON Lines. Les requêtes de l'API en échec (4xx sauf
   401/404, 5xx avec pile) sont journalisées. Les erreurs JavaScript de l'interface,
   déjà envoyées à `POST /api/erreurs-interface` (ADR 0053), sont journalisées en ERROR
   avec leur pile sous le composant `estran.interface.client`. Nouvelle page « Débogage »
   (Journaux, Niveaux, Fichiers) ; la page « Journal » des spans reste telle quelle.
7. **Application de bureau.** Tauri écrit `journaux/bureau.log` (même format texte :
   changements d'état du cœur, lancements, relances, paniques) et la sortie brute du cœur
   qu'il lance va dans `journaux/coeur-sortie.log` ; les deux se lisent dans l'onglet
   « Fichiers ». Aucune dépendance Rust nouvelle.
8. **Ligne de commande.** `estran journaux afficher|niveaux|niveau|fichiers`, avec les
   mêmes filtres, `--suivre` et `--json`.

## Conséquences

- Un problème se diagnostique depuis l'interface : passer le composant en cause en DEBUG
  pour une heure, reproduire, filtrer sur ERROR ou sur la trace, exporter le résultat.
- Volume : à INFO, quelques centaines de lignes par heure ; à DEBUG, chaque requête de
  l'API produit une ligne. La rétention et l'expiration des surcharges bornent la base.
- Plusieurs processus écrivent `telemetrie.db` en même temps : SQLite en WAL le permet,
  l'attente de verrou évite les échecs ; un lot qui échoue est compté comme écarté.
- `superviseur.log` passe de la racine des données à `journaux/` (le chemin donné par
  `estran bureau preparer` suit).
- Pas de SDK de journalisation externe ni d'export OTLP des journaux pour l'instant : le
  format de la table reste proche du modèle de journaux d'OpenTelemetry pour le permettre.
