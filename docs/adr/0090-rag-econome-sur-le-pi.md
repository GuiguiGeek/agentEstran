# ADR 0090 : RAG économe sur le Raspberry Pi (un embedding par processus, lecteur séparé, exécuteur dédié)

- Statut : proposée
- Date : 2026-12-16
- Demande : Guillaume, 16 décembre (issue #121)

## Contexte

L'analyse du 15 décembre relevait trois coûts du RAG surtout sensibles sur un Raspberry Pi :

1. Plusieurs `EmbedderONNX` dans un même processus (boucle, surveillance des sources,
   forum, API pour chaque agent), environ 100 à 150 Mo chacun, et l'arène mémoire d'ONNX
   Runtime qui garde ses tampons après chaque lot.
2. Une seule connexion SQLite par `rag.db`, sous un `RLock` : une transaction d'indexation
   bloquait les recherches de la boucle (et le fil d'événements quand la lecture y est faite)
   pendant toute sa durée.
3. Tout le travail du RAG passait par `asyncio.to_thread`, dont le pool par défaut (8 fils sur
   un Pi 4) est partagé avec le reste : une indexation longue pouvait affamer les lectures de
   l'interface.

## Décision

1. **Un embedding par processus.** `embedder_onnx_partage(dossier, catalogue)` rend
   l'exemplaire du processus ; l'agent, ses sous-agents (dans leur processus), la
   reconstruction et l'API passent par lui. L'API le charge à la première recherche et le
   libère après `LIBERER_EMBEDDING_S` (600 s) sans usage ; les agents le gardent.
2. **Arène coupée sur le Pi** : `SessionOptions.enable_cpu_mem_arena = False` quand
   `detecter_systeme()` rend `raspberrypi`. Ailleurs, l'arène reste (plus rapide).
3. **Lecteur séparé.** `BaseRag` ouvre, au premier `lire()`, une seconde connexion en lecture
   seule (`mode=ro`, WAL) protégée par son propre verrou. Une lecture faite par le fil qui tient
   la transaction passe par l'écrivain pour voir ses propres écritures (compteur par fil). Les
   extensions (sqlite-vec) sont chargées dans les deux connexions par `BaseRag.etendre`. Une
   base `:memory:` garde une connexion unique.
4. **Exécuteur dédié.** `en_fil_rag` (2 fils, `estran-rag-*`, contexte transmis comme
   `to_thread`) porte `BaseRag.en_fond` et `EmbedderONNX.vectoriser`.

## Options écartées

- **Embedding porté par la passerelle des modèles (ADR 0052)** : la solution la plus économe
  (un seul modèle pour toute la machine), mais elle demande un protocole d'échange des vecteurs
  entre processus et la gestion de la passerelle absente. Reportée : à reprendre si la mesure
  sur le Pi montre que les sous-agents en parallèle restent trop gourmands.
- **Pool de connexions en lecture** : inutile tant que les lectures sont courtes ; un seul
  lecteur suffit à ne plus attendre l'indexation.

## Conséquences

- Plus d'un modèle en mémoire par processus ; l'API rend la mémoire de son modèle après dix
  minutes sans recherche. Gain réel sur le Pi à mesurer (outil d'endurance, ADR 0051).
- Une recherche voit l'état validé de l'index pendant une indexation, sans attendre.
- Aucun changement de contrat, de schéma ni de configuration.
