# ADR 0009 : RAG, embedding local sur CPU et index vectoriel sqlite-vec

- Statut : proposée
- Date : 2026-12-08

## Contexte

Étape 3.2 du lot 3 (EF-RAG-05). L'embedding doit tourner sur CPU, Raspberry Pi compris, sans
service payant, et rester bon en français. Chaque index doit connaître le modèle qui l'a
produit, et un changement de modèle ne doit pas interrompre la recherche (ET-RAG-01).
L'indexation ne doit pas affamer les boucles (ET-RAG-02), et la recherche doit répondre en
moins de 500 ms pour 100 000 portions sur un PC (ET-RAG-03).

## Décision

1. **Modèle par défaut** : *multilingual-e5-small* quantifié int8 (export ONNX de
   `Xenova/multilingual-e5-small`, 384 dimensions, 118 Mo, licence MIT), exécuté par ONNX
   Runtime sur CPU, tokenizer `tokenizers` (déjà présent avec LiteLLM).
2. **Téléchargement figé et vérifié** : révision Git du dépôt de modèle fixée dans le code,
   SHA-256 de chaque fichier vérifié avant usage, fichier refusé et supprimé sinon. Commande
   `estran rag modele telecharger | etat`, fichiers sous `<racine>/modeles/embedding/`.
3. **Préfixes e5** (`passage: `, `query: `) : le contrat `Embedder` passe en 0.2.0 avec le
   paramètre `requete`.
4. **Calcul** : moyenne des états cachés pondérée par le masque d'attention, normalisation L2 ;
   lots de 16 textes triés par longueur ; fils ONNX plafonnés (2 par défaut, ET-RAG-02).
5. **macOS Intel** : ONNX Runtime n'y publie plus de roue. La dépendance est exclue sur cette
   plateforme par un marqueur, et `EmbedderReseau` délègue à un serveur d'embedding du
   réseau (Ollama, vLLM) par LiteLLM ; c'est aussi l'option pour décharger un Pi.
6. **Index vectoriel** : sqlite-vec (`vec0`, distance cosinus) dans `rag.db` (ADR 0007), une
   table par modèle, nom dérivé de l'identifiant du modèle (nom et révision). Registre
   `vec_index` : le premier index est actif ; un index d'un nouveau modèle est « en
   construction » à côté, puis `activer()` bascule dans une transaction et retire l'ancien
   (ET-RAG-01). Colonne de métadonnées `source` pour filtrer sans post-filtrage.

## Conséquences

- Nouvelles dépendances : `onnxruntime`, `sqlite-vec`, `numpy` (roues Windows, macOS ARM,
  Linux x86-64 et arm64). sqlite-vec reste en 0.1.x (risque R-02), isolé derrière le contrat.
- Python doit autoriser les extensions SQLite : c'est le cas des Python installés par uv ;
  sinon, message d'erreur explicite.
- Mesure en conteneur (x86-64) : recherche exacte des 30 plus proches parmi 100 000 vecteurs
  de 384 dimensions en 80 ms environ, 140 ms à froid ; insertion de 100 000 vecteurs en 6 s.
  À remesurer sur Raspberry Pi 5 à l'étape 3.7.
- Le test sur le vrai modèle télécharge 135 Mo : il est désactivé par défaut
  (`ESTRAN_TEST_EMBEDDING_REEL=1`) pour garder la CI rapide et gratuite.
