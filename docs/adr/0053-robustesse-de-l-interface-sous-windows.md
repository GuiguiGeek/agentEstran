# ADR 0053 : robustesse de l'interface et des appels sortants sous Windows

- Statut : proposée
- Date : 2026-12-10

## Contexte

Premier essai réel de l'application de bureau sous Windows (installateur NSIS, cœur gelé
PyInstaller, WebView2). Quatre constats :

1. **Appels sortants en échec dans l'assistant.** La vérification de la clé Gemini et du jeton
   Telegram rendait « connexion impossible », avec un conseil générique sur `HTTPS_PROXY`,
   alors que la machine accède à Internet. Python vérifie les certificats avec sa propre
   liste (`certifi`), pas avec celle du système : sur un poste d'entreprise, un proxy ou un
   antivirus qui inspecte le HTTPS présente un certificat signé par une autorité interne,
   connue de Windows mais pas de `certifi`. Le message ne montrait pas l'erreur réelle.
2. **Coûts, Machine et Observation : écran vide.** Ces trois pages sont chargées à la demande
   (ECharts). Une erreur de chargement ou de rendu, sans limite d'erreur, démontait toute
   l'application React : plus d'en-tête, plus de navigation, il fallait relancer le cœur.
   La cause exacte sous WebView2 n'a pas pu être reproduite sous Linux (Chromium) avec les
   mêmes données et le même thème ; une piste connue est le type MIME de `.js` lu dans le
   registre de Windows par Python (`text/plain` sur certaines machines).
   *Cause trouvée ensuite : le prototype d'objet gelé par Tauri, voir l'ADR 0056.*
3. **`kanban.lister` trois fois toutes les 2 s.** La relève du bus (`intervalle_releve_s`,
   2 s) regardait aussi le kanban partagé à chaque passage, ce qui lit trois colonnes du
   kanban de l'agent ; chaque lecture était tracée et noyait le Journal.
4. **Clés d'accès impossibles dans la fenêtre.** Elle ouvrait `http://127.0.0.1:<port>/` ;
   WebAuthn refuse une adresse IP.

## Décision

- **Certificats du système** : `estran.certificats.utiliser_magasin_systeme()` branche
  `truststore` (dépendance pure Python, déjà présente par transitivité, désormais directe)
  au lancement de chaque processus (CLI, superviseur, agents, sous-agents, passerelle) :
  httpx, LiteLLM et urllib vérifient avec le magasin de Windows, macOS ou Linux. Repli sur
  `certifi` si `truststore` échoue ; `CERTIFICATS_ESTRAN=certifi` force le repli (diagnostic ;
  le nom évite le préfixe `ESTRAN_`, réservé aux surcharges d'`estran.yaml`).
- **Erreurs expliquées** : `estran.diagnostic_reseau.diagnostiquer` reconnaît la panne
  (certificat refusé, DNS, délai, connexion refusée, proxy, interdiction du système) et rend
  les causes possibles, chacune avec sa résolution, plus le détail technique exact. L'API
  peut répondre `{"detail": {"message", "causes", "detail"}}` (`erreur_expliquee`) ; toute
  exception imprévue devient une réponse 500 de ce format, tracée (`api.erreur`). Côté
  interface, `MessageErreur` affiche message, causes et détail repliable ; à défaut de
  causes venues de l'API, un catalogue par code HTTP (0 = cœur injoignable, 401, 403, 404,
  409, 421, 422, 429, 5xx) les fournit.
- **Limite d'erreur** autour de chaque page (et de toute l'application) : une page qui
  plante affiche un message expliqué, « Recharger la page » et le retour au tableau de bord,
  la navigation restant active. Le chargement à la demande est réessayé une fois. Les
  erreurs JavaScript partent au journal du cœur (`POST /api/erreurs-interface`, au plus
  10 par minute et par onglet, 30 par minute côté cœur ; événement `interface.erreur`).
  Les types MIME des ressources de l'interface sont fixés au démarrage de l'API.
- **Lectures discrètes** : `telemetrie.operations_discretes` (par défaut `kanban.lister`,
  `kanban.lire`, `kanban.eligible`, `registreconsommation.totaux`,
  `sessionsproactives.lister`, `journalboucle.boucles_ouvertes`) ne sont tracées qu'en
  erreur ou au-delà de `telemetrie.seuil_lecture_lente_ms` (250 ms). Liste vide : tout
  tracer.
- **Kanban partagé** : regardé au plus une fois par `limites.intervalle_kanban_partage_s`
  (agents.yaml, 15 s par défaut) ; la relève du bus garde son rythme.
- **Fréquences de l'interface** : section `actualisation:` d'`interface.yaml`, réglable dans
  Apparence (flux en direct 1 s, pour tenir EF-TDB-02 ; tableau de bord, agents et machine
  15 s ; planification 60 s ; observation 30 s).
- **Fenêtre de bureau sur `http://localhost:<port>/`** : même cœur, clés d'accès possibles.

## Conséquences

- Plus besoin de régler `HTTPS_PROXY` quand le proxy est déclaré dans Windows (urllib lit le
  registre) ; un proxy configuré seulement par script PAC reste à déclarer dans
  `HTTPS_PROXY`, ce que dit le diagnostic.
- Les spans ordinaires des lectures répétées disparaissent du Journal ; les lentes et les
  erreurs restent. `BusEvenements.ecartes` compte les spans écartés.
- Une nouvelle carte du kanban partagé est prise en 15 s au plus, au lieu de 2 s.
- L'écran vide sous Windows n'est pas reproduit ici : s'il revient, la page affichera
  l'erreur exacte et le Journal la gardera (`interface.erreur`), ce qui permettra de la
  corriger à coup sûr.
