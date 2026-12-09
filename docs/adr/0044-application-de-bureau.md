# ADR 0044 : application de bureau Tauri et cœur Python en processus compagnon

- Statut : proposée
- Date : 2026-12-09

## Contexte

Sur ordinateur, Estran DOIT fournir une fenêtre native et une icône dans la barre système qui
affichent le tableau de bord et signalent l'état des agents et les approbations en attente
(EF-GUI-01), sans rien à installer à la main (EF-INS-02). Les spécifications techniques
prévoient Tauri, le cœur Python livré comme exécutable autonome par cible (ET-PLT-01) et lancé
comme processus compagnon surveillé et relancé (ET-PLT-02). Le cœur doit aussi pouvoir tourner
seul, en service (`estran demarrage installer`). L'interface web existe déjà (ADR 0015) et
exige une session (ADR 0038).

## Décision

1. **Cœur gelé par PyInstaller, en mode « dossier »** (`desktop/coeur/estran-coeur.spec`).
   Le mode « fichier unique » se décompresserait à chaque lancement d'agent. L'exécutable
   `estran-coeur` remplace l'interpréteur : le superviseur, les agents, les sous-agents et le
   bac à sable relancent `sys.executable -m estran …`, `-I -c CODE` ou `-I script.py`, et le
   point d'entrée (`desktop/coeur/estran_coeur.py`) imite ces formes. Aucun code d'Estran ne
   change pour être gelé, sauf le bac bubblewrap qui monte le dossier de l'exécutable gelé.
   Toute la bibliothèque standard est embarquée (outil « exécuter du code »), ainsi que la
   configuration par défaut. Taille : environ 450 Mo décompressés (LiteLLM, ONNX Runtime).
2. **`estran bureau preparer`** crée `<dossier de données>/config/` à partir de la
   configuration livrée, sans jamais écraser un fichier, et donne en JSON les chemins
   (racine, `interface.json`, `bureau.jeton`, journal). L'application lance ensuite le cœur
   avec ce dossier comme dossier courant : `config/*.yaml` et `.env` y désignent ces fichiers,
   sans option nouvelle pour le superviseur. L'assistant de premier lancement part de là.
3. **Jeton de l'application de bureau.** Le processus de l'API tire un jeton à chaque
   démarrage et l'écrit dans `<racine>/bureau.jeton` (droits 600, retiré à l'arrêt), comme
   `acces.json`. L'en-tête `X-Estran-Bureau` n'ouvre que `/api/bureau/*` : résumé (agents,
   approbations, alertes), point de sauvegarde avant mise à jour, arrêt propre. Le reste de
   l'API reste derrière la session. Un fichier plutôt qu'une variable d'environnement : le
   cœur lancé en service est vu de la même façon, et rien ne passe aux agents.
4. **Surveillance** (`desktop/src-tauri/src/coeur.rs`) : un cœur qui répond déjà (service)
   est rattaché sans en lancer un second ; sinon l'application lance `estran-coeur
   superviseur`, lit son résumé toutes les 2 s, le relance après un crash avec un délai qui
   double (2 à 60 s), le tue s'il ne répond plus pendant 2 minutes, et suspend les relances
   après 5 plantages en 10 minutes, avec un message clair et l'accès au journal. Sous
   Windows, l'arrêt propre passe par `POST /api/bureau/arreter` (un processus sans console ne
   reçoit pas Ctrl+Break).
5. **Fenêtre** : une page livrée avec l'application (`desktop/interface/chargement.html`)
   tant que le cœur n'est pas prêt, puis l'interface web du cœur, la même que dans un
   navigateur (ET-UI-01). Fermer la fenêtre la cache ; Estran reste dans la barre système.
   Un second lancement ramène la fenêtre (instance unique). Les liens externes s'ouvrent dans
   le navigateur par défaut.
6. **Sécurité de la fenêtre** : seules les pages livrées ont une permission (capacité
   `pages-locales`), et chaque commande vérifie en plus l'origine de l'appel ; l'interface
   servie par le cœur ne peut appeler aucune commande de l'application. Politique de sécurité
   stricte (aucun script ni style en ligne).
7. **Barre système** : menu natif (lu par Narrateur, VoiceOver, Orca) avec l'état du cœur,
   le résumé des agents, les approbations en attente et les alertes ouvertes (chacun ouvre la
   page correspondante), les mises à jour, la relance du cœur, la désinstallation et
   « Quitter ». L'icône prend une pastille quand une approbation ou une alerte attend ; une
   notification du système annonce chaque nouvelle approbation.
8. **Pages locales accessibles** : HTML et JavaScript sans dépendance, couleurs des thèmes
   Estran clair et sombre, régions `aria-live` polies, cibles de 44 px, contraste élevé et
   réduction des animations du système respectés ; tests axe-core en clair, en sombre et à
   320 px (`desktop/e2e`).

## Conséquences

- Les installateurs sont gros (le cœur seul pèse environ 150 Mo compressé). Réduire LiteLLM ou
  ONNX Runtime à ce qui sert est une piste pour le lot 7.
- Un agent qui lance un script Python l'exécute avec l'interpréteur gelé : seuls la
  bibliothèque standard et les paquets d'Estran sont disponibles.
- Quitter l'application arrête le cœur qu'elle a lancé, pas un cœur lancé en service.
- Sous Linux, un clic sur l'icône n'ouvre pas la fenêtre (limite des indicateurs
  AppIndicator) : le menu le propose.
- Le cœur de l'application de bureau et celui d'une installation `uv` partagent le même
  dossier de données par défaut : l'un ou l'autre tourne, jamais les deux (verrou du
  superviseur).
