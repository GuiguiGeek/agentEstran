# ADR 0012 : dépôt d'état Git et points de sauvegarde

- Statut : proposée
- Date : 2026-12-08

## Contexte

Les spécifications fonctionnelles (section 12) demandent que tout l'état d'une installation
soit versionné dans un dépôt Git distinct du code, pour déplacer une installation d'une
machine à l'autre et reprendre exactement où elle en était, « comme un point de sauvegarde de
jeu vidéo ». Les spécifications techniques (5.4 et 5.5) fixent l'arborescence, le déterminisme
(ET-VER-01), une bibliothèque Git embarquée (ET-VER-02), Git LFS pour les gros fichiers
(ET-VER-03), un scanner de secrets bloquant (ET-VER-04), la création et la restauration des
points (ET-SAV-01 à 04) et un verrou d'instance (ET-SAV-05). L'ADR 0002 a posé les fondations
(JSON canonique, sélection par `modifie_le`, colonne `exporte_jusqu_a`) et un crochet
« avant migration » à remplacer.

## Décision

1. **Paquet `estran.persistance.sauvegarde`**, couche d'infrastructure comme le reste de la
   persistance. Le noyau ne l'importe pas ; `dulwich` rejoint la liste des dépendances
   interdites au noyau (test d'architecture).
2. **dulwich** (Apache 2.0, Python pur avec accélérations optionnelles, roues pour Windows,
   macOS, Linux x64 et arm64) plutôt que pygit2 (libgit2, licence GPL avec exception, roues
   moins sûres sur Pi) ou un binaire Git livré. Le dépôt est réglé localement pour ne rien
   hériter de la machine : ni signature de commit ou d'étiquette (une signature SSH globale
   faisait échouer les commits), ni conversion de fins de ligne, ni crochets. Branche `main`.
3. **Lecture brute des bases** (`sqlite3` et structure réelle des tables) plutôt que par les
   modèles ORM : une base en retard de migrations s'exporte et s'importe telle qu'elle est.
   C'est ce qui permet de prendre un point juste avant une migration, et de restaurer un
   export plus ancien (EF-MIG-03). Les colonnes déclarées `JSON` sont décodées pour que le
   dépôt montre des objets lisibles. Toute table, y compris celles des lots suivants, est
   exportée : une table sans règle propre va dans `agents/<agent>/donnees/<table>.jsonl`.
4. **Arborescence** (section 5.4) : une carte par fichier (`kanban/cartes/<id>.json`),
   historique des boucles, tours, actions et approbations par mois de création
   (`boucles/<AAAA-MM>/<table>.jsonl`), points de reprise par mois, index des objets,
   annuaire commun, configuration (`config/*.yaml`, qui ne contient que des noms de secrets).
   Le mois de création ne change jamais : une ligne ne change jamais de fichier.
5. **Manifeste** `manifest.yaml` : version du format (1), version d'Estran, machine, date,
   point, révision de schéma de chaque base, et pour chaque fichier sa table, son nombre de
   lignes et son empreinte SHA-256.
6. **Export incrémental** (ET-SAV-02) : par table, lecture de `id` et `cree_le` seulement
   (index) pour savoir quel fichier contient quoi, puis relecture complète des seuls fichiers
   qui ont une ligne modifiée depuis le point précédent (borne inclusive), un nombre de lignes
   différent (suppression) ou qui sont nouveaux. Les fichiers orphelins sont supprimés.
   L'export est complet si le dernier point inscrit n'est pas la tête du dépôt (dépôt modifié
   à la main, crash entre commit et inscription) ou si la révision de schéma d'une base a
   changé. Les tests vérifient qu'incrémental et complet donnent les mêmes octets.
7. **Pause minimale** (ET-SAV-01) : les agents ne sont en pause que pendant la copie à chaud
   des bases dans un instantané (quelques millisecondes par base) ; l'export se fait ensuite
   depuis l'instantané, agents relancés. La pause est un gestionnaire de contexte fourni par
   le superviseur (`Pause`), qui attend la fin du tour courant de chaque agent.
8. **Scanner de secrets avant toute écriture** (ET-VER-04) : le plan d'export est calculé en
   mémoire, scanné (motifs du filtre de masquage, affectations de mot de passe, identifiants
   dans une URL, entropie ≥ 4,5 bits sur un jeton base64 qui mêle casses et chiffres), puis
   seulement écrit. Un blocage ne laisse donc aucun secret sur le disque du dépôt. Les objets
   texte de 5 Mo au plus sont scannés aussi. La valeur détectée n'est jamais affichée : son
   empreinte SHA-256 suffit à l'autoriser dans `.secrets-autorises` (versionné).
9. **Git LFS sans binaire** (ET-VER-03) : `.gitattributes` route `assets/` et `archive/` vers
   LFS ; Estran écrit lui-même les pointeurs dans l'arbre et range le contenu dans
   `.git/lfs/objects` (disposition de `git lfs`). Les objets de nature `asset` vont sous
   `assets/`, tous les autres sous `archive/`.
10. **Étiquettes** `sauvegarde/<AAAAMMJJTHHMMSSZ>-<nom>` (nom sans accents, compatible Git),
    suffixe `-2`, `-3`… en cas de collision. Le point est ensuite inscrit dans
    `commun.db` (`point_sauvegarde`, migration commune `0002` : agent et carte d'origine,
    EF-SAV-04). Un verrou `.git/estran-point.lock` empêche deux points simultanés.
11. **Restauration** (ET-SAV-03) : refus si un agent de la machine tient encore son verrou,
    point automatique de l'état courant, base neuve au schéma du point, import, contrôle des
    clés étrangères, **contrôle d'intégrité par réexport** (chaque fichier doit redonner le
    même nombre de lignes et la même empreinte que le manifeste, EF-MIG-04), migrations
    jusqu'au schéma courant, objets manquants remis au magasin depuis LFS, bascule avec
    retour arrière (anciennes bases dans `sauvegardes/avant-restauration-<date>/`), puis
    point complet « après restauration ». Restauration partielle par agent (EF-SAV-06).
    La liste des points n'est pas restaurée : l'historique du dépôt ne recule pas.
12. **Avant de restaurer**, `apercu` liste les actions externes faites depuis le point, qui
    ne seront pas annulées (EF-SAV-07), et les actions « en cours » ou « inconnue » du point
    (ET-SAV-04), aussi rendues après restauration pour présentation avant reprise.
13. **Verrou d'instance** (ET-SAV-05, EF-MIG-05) dans le dépôt d'état,
    `agents/<agent>/instance.lock` (machine, depuis, échéance), committé avec chaque point :
    il voyage avec l'état. Bail de 10 minutes par défaut ; un verrou valide d'une autre
    machine est refusé, un verrou périmé n'est repris qu'avec confirmation. Une machine est
    identifiée par un ULID rangé dans `<données>/machine.json`, jamais exporté.
14. **Crochet avant migration** : `estran donnees initialiser` prend un point Git avant la
    première migration (EF-SAV-02) ; la copie à chaud reste le repli si le point échoue.

## Hors de cette étape

- Synchronisation GitHub (EF-VER-07, ET-VER-06) : jeton du coffre, envoi LFS par l'API
  batch ; d'ici là, migrer = copier le dossier `etat-estran` (avec `.git`) puis
  `estran sauvegarde restaurer`.
- Chiffrement de `memoire/`, `bible/`, `archive/` (ET-VER-05) : avec le coffre (lot 4).
- Points automatiques en fin de carte, quotidiens et avant suppression en masse : le
  superviseur (étape 1.6) appelle `PointsSauvegarde.creer` selon `sauvegardes:`.
- Index RAG (`rag.db`) : non exportés (EF-VER-04), reconstruits ; définitions des sources
  (`rag/sources.yaml`) dès qu'elles vivent en configuration.

## Conséquences

- Une nouvelle table est exportée et restaurée sans code de plus ; lui donner un
  emplacement propre se fait dans `arborescence.py`. Changer la forme des fichiers impose
  d'incrémenter `VERSION_FORMAT`.
- `commun.db` passe au schéma 2 ; une nouvelle migration commune part de `0002`.
- Le superviseur doit fournir la pause, prendre, renouveler et libérer les verrous
  d'instance, et passer `agents_arretes=True` à la restauration après avoir arrêté les
  agents.
