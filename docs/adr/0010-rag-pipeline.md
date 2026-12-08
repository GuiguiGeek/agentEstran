# ADR 0010 : RAG, pipeline d'indexation et de recherche

- Statut : proposée
- Date : 2026-12-08

## Contexte

Les briques du RAG (ADR 0007 et 0009) doivent s'enchaîner : indexation incrémentale d'une
source (spécifications techniques 7.1) et recherche à trois niveaux fusionnés (7.2), avec une
mesure du rappel@10 par projet (ET-RAG-05). La boucle (ADR 0008) n'en dépend pas encore :
l'outil de recherche de l'agent viendra avec les outils de base (lot 4).

## Décision

1. **`MoteurRag`** (`modules/rag/pipeline.py`), un par agent, sur `agents/<agent>/rag.db`.
   La table `rag_portion` fait foi (texte, titres, hashtags, empreinte, doublon, modèle
   d'embedding, date) ; les trois index s'y rattachent par l'identifiant de portion.
2. **Une transaction par lot** : `BaseRag.transaction` devient réentrante, et un lot de
   portions s'écrit avec ses trois index en une seule transaction (tout ou rien).
3. **Incrémental** : l'état du connecteur (empreintes ou dernier commit) est conservé dans
   `rag_source` ; une portion à l'empreinte inchangée n'est ni réétiquetée ni revectorisée ;
   une portion disparue est retirée partout ; une empreinte connue ailleurs est notée
   `doublon_de` mais reste indexée (la recherche doit trouver les deux emplacements).
4. **Recherche** : analyse de la requête, puis les trois recherches en parallèle (30
   candidats chacune), fusion RRF, filtre facultatif par source ; chaque résultat dit quels
   niveaux l'ont trouvé. Le texte vectorisé d'une portion est précédé de son chemin de titres.
5. **Étiquetage** par règles dans la commande `estran rag` (aucun modèle requis) ; le
   pipeline accepte l'étiqueteur par modèle quand la configuration des modèles est chargée.
6. **Évaluation** : `estran rag evaluer questions.yaml` mesure le rappel@k (documents attendus
   sous la forme `source/chemin`) ; premier jeu de référence sur le dépôt d'Estran dans
   `evals/rag/`.

## Conséquences

- Commandes : `estran rag indexer --dossier | --depot`, `estran rag chercher`, `estran rag
  evaluer`. Un dépôt Git est cloné sous `agents/<agent>/sources/<nom>`.
- La recherche vectorielle rend toujours ses *k* plus proches voisins, même lointains : la
  fusion les classe bas ; un seuil de similarité pourra être ajouté après mesure du rappel.
- Restent : voisins sémantiques des hashtags, file d'embedding partagée entre agents,
  surveillance périodique des sources (avec le superviseur), connecteur web (3.6), mesures
  sur Raspberry Pi 5 (3.7).
