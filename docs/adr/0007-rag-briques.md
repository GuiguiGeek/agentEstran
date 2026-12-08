# ADR 0007 : RAG, découpage, index plein texte flou, hashtags et fusion

- Statut : proposée
- Date : 2026-12-08

## Contexte

Le lot 3 livre le RAG à trois niveaux (EF-RAG) : vectoriel, hashtags et plein texte flou,
fusionnés. Les spécifications techniques (section 7) fixent le découpage par structure
(400 tokens, recouvrement 50, tableaux et code jamais coupés, une fonction par portion),
FTS5 en trigrammes et RapidFuzz pour les noms propres, des hashtags normalisés et une
Reciprocal Rank Fusion pondérée (1 / 0,7 / 1). Tout doit tourner sur un Raspberry Pi, sans
service externe ni surcoût. Cette décision couvre les briques sans embedding (étapes 3.1, 3.3,
3.4, 3.5) ; l'embedding et l'index vectoriel (3.2) feront l'objet de la suivante.

## Décision

1. **Base `rag.db` à part, hors Alembic.** Les index sont reconstructibles à partir des
   sources (spécifications techniques, 5) : ils vivent dans leur propre fichier SQLite (WAL),
   un par agent, et chaque index crée ses tables au besoin. Un changement de format se règle
   en reconstruisant l'index, pas par migration. Accès par `sqlite3` direct (`BaseRag`) :
   les tables virtuelles (FTS5, sqlite-vec) passent mal par l'ORM, et la recherche doit
   tenir sous 500 ms pour 100 000 portions (ET-RAG-03).
2. **Tokens estimés** à 4 caractères par token pour le découpage : pas de tokenizer à charger,
   et l'écart sur une taille cible est sans conséquence.
3. **Identifiant de portion stable** : empreinte de (source, chemin) et position. Une portion
   modifiée garde son identifiant et change d'empreinte SHA-256 (nouveau champ
   `Portion.empreinte`) : on remplace ses entrées au lieu d'en ajouter. Le contrat
   `Decoupeur` passe en 0.2.0 (`source` et `chemin` facultatifs).
4. **Extraction vers Markdown** : HTML converti avec la bibliothèque standard ; Python découpé
   par `ast` (une classe trop longue l'est par méthode) ; les autres langages, aux lignes
   vides de premier niveau d'accolades. PDF et Office viendront avec des dépendances
   optionnelles.
5. **Connecteurs** dossier (empreintes, sans service de surveillance : portable et robuste aux
   redémarrages) et dépôt Git (`git diff` entre le dernier commit indexé et la tête après
   `fetch`). Ils ne font que lire et refusent tout chemin hors de leur racine.
6. **Plein texte flou** : texte indexé normalisé (minuscules, sans accents), ce qui évite de
   dépendre de l'option `remove_diacritics` du tokenizer trigram (SQLite 3.45 et plus) ;
   vocabulaire par portion dans une table dédiée pour la distance d'édition (RapidFuzz),
   tolérance 2, ramenée à 1 sous 6 lettres pour limiter le bruit.
7. **Hashtags** : modèle du rôle `etiquetage` par lots de 8, réponse JSON ; complétés ou
   remplacés par un étiqueteur à règles (titres, identifiants, noms propres, fréquence) si la
   réponse manque ou si le modèle est indisponible. Normalisation : minuscules, sans accents,
   `CamelCase` et `snake_case` en tirets, singulier approché, synonymes par projet. Recherche
   par correspondance exacte pondérée par l'IDF, puis approchée (similarité ≥ 85).
8. **Fusion** : RRF (*k* = 60), bonus de 10 % par niveau supplémentaire qui trouve la portion.
   Mise en forme : `<documents nature="donnees">`, une balise `<portion>` par portion avec
   source, chemin, titres et date, texte échappé (pas d'évasion de balise), budget de tokens.

## Conséquences

- Nouvelle dépendance : `rapidfuzz` (roues pour Windows, macOS, Linux x86-64 et arm64).
- La recherche plein texte charge le vocabulaire en mémoire à la première requête après une
  écriture (environ 0,3 s pour 100 000 portions de 60 mots), puis répond en moins de 20 ms.
- Les voisins sémantiques des hashtags, l'indexation transactionnelle dans les trois index et
  la commande `estran rag` arrivent avec le pipeline, après l'index vectoriel.
