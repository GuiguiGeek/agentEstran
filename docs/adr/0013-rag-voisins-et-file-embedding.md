# ADR 0013 : RAG, voisins sémantiques des hashtags et file d'embedding partagée

- Statut : proposée
- Date : 2026-12-08

## Contexte

Deux points restants des spécifications techniques (7.1 et 7.2) : la recherche par hashtags
doit passer par la correspondance exacte « puis voisins sémantiques des hashtags », et
l'embedding se fait « par lots sur CPU, dans une file à basse priorité partagée entre
agents ». Les agents sont des processus distincts (ADR 0011) ; un Raspberry Pi ne supporte
pas deux indexations simultanées sans affamer les boucles (ET-RAG-02).

## Décision

1. **Voisins sémantiques** : chaque hashtag du vocabulaire est vectorisé une fois, avec le
   modèle d'embedding courant et le préfixe de requête (comparaison symétrique terme à terme),
   dans la table `hashtag_vecteur` de `rag.db`. À la recherche, les hashtags candidats sont
   vectorisés **dans le même appel que la requête**, comparés à tout le vocabulaire par
   produit matriciel numpy (vocabulaire petit : pas d'index dédié), et les voisins de
   similarité ≥ 0,85 (5 au plus par hashtag) s'ajoutent à la recherche avec un poids de
   0,8 × similarité. Les hashtags qui ne sont plus portés par aucune portion sont oubliés.
2. **File d'embedding** (`FileEmbedding`, enveloppe de tout `Embedder`) :
   - entre processus, un verrou de fichier `<racine>/verrous/embedding.lock` (`flock` ou
     `msvcrt.locking`, libéré par le système si le processus meurt) : un seul agent vectorise
     des documents à la fois, par lots de 16 ;
   - dans un processus, une requête passe devant les lots d'indexation et ne prend pas le
     verrou de fichier : elle n'attend au plus que la fin du lot en cours.
   Pas de serveur d'embedding dédié : rien à installer ni superviser, et chaque processus
   garde son modèle en mémoire (environ 150 Mo pour e5-small int8).

## Conséquences

- La commande `estran rag` passe par la file. Le superviseur pourra l'utiliser de même pour
  les agents qu'il lance.
- Avec beaucoup d'agents sur une même machine, la mémoire des modèles se multiplie : un
  serveur d'embedding partagé (déjà possible via `EmbedderReseau`) resterait l'option.
- Changer de modèle d'embedding revectorise aussi les hashtags (une ligne par modèle).
