# Évaluation

Jeu de tâches de référence rejoué à chaque changement de modèle, de prompt ou de module :
qualité, coût, latence, rappel@10 du RAG, perte après compaction (EF-QUA-06, ET-RAG-05).
Premières tâches au lot 1, jeu complet au lot 7.

- `rag/` : rappel@10 du RAG (`estran rag evaluer`).
- `compaction/` : perte après compaction (`estran compaction evaluer`, ADR 0031) ;
  `--sans-modele` pour une mesure gratuite, sans exactitude.
