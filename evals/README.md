# Évaluation

Jeu de tâches de référence rejoué à chaque changement de modèle, de prompt ou de module :
qualité, coût, latence, rappel@10 du RAG, perte après compaction (EF-QUA-06, ET-RAG-05).
Premières tâches au lot 1, jeu complet au lot 7.

- `rag/` : rappel@10 du RAG (`estran rag evaluer`).
- `compaction/` : perte après compaction (`estran compaction evaluer`, ADR 0031) ;
  `--sans-modele` pour une mesure gratuite, sans exactitude.
- `taches/` : jeu de tâches de référence de l'agent complet (`estran taches evaluer`,
  ADR 0051) ; simulé et gratuit par défaut (CI), `--reel` avec les modèles configurés,
  `--reference` pour comparer qualité, coût et latence à un passage précédent.
- `endurance/` : endurance (72 h, crashs provoqués) et charge d'un vrai superviseur
  (`uv run python evals/endurance/endurance.py endurance|charge`, ADR 0051) ; à lancer
  sur le Raspberry Pi.
- `performance/` : mesures de la section 13.3 (démarrage, RAM, surcoût par tour, RAG).

Essais sur le matériel du propriétaire (Pi 5, 72 h, vraies clés) : voir le
[guide de recette matériel](../docs/recette/guide-materiel.md).
