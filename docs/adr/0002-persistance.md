# ADR 0002 : persistance

- Statut : proposée
- Date : 2026-12-08

## Contexte

Les spécifications techniques (section 5) demandent SQLite en mode WAL, SQLAlchemy 2 et
Alembic, des identifiants ULID, un fichier par agent plus un fichier commun, un stockage des
contenus volumineux adressé par contenu, et un export déterministe vers un dépôt Git d'état
avec points de sauvegarde (étape 1.7). L'ADR 0001 interdit au noyau de dépendre d'une
bibliothèque d'implémentation.

## Décision

1. **Paquet d'infrastructure `estran.persistance`**, au même niveau que `modules`. Le noyau
   et les interfaces ne l'importent pas (test d'architecture étendu à `sqlalchemy` et
   `alembic`). Les modules qui implémentent `Kanban`, `Memoire`, `Bible`… s'appuieront sur lui.
2. **Deux métadonnées, deux suites de migrations** : `agent.db` (projets, cartes, dépendances,
   boucles, tours, points de reprise, actions, approbations) et `commun.db` (annuaire des
   agents, points de sauvegarde). Les entités des lots suivants arrivent par migration avec
   leur lot. Les migrations sont livrées dans le paquet et lancées par Estran lui-même
   (`estran donnees initialiser`), jamais par la commande `alembic` de l'utilisateur.
3. **Colonnes communes** : `id` ULID (générateur maison monotone, sans dépendance),
   `cree_le`, `modifie_le` (indexée, pour l'export incrémental) et `version_schema`.
4. **Dates en texte ISO 8601 UTC à largeur fixe** (`2026-12-08T20:00:00.000000Z`) : triables
   comme du texte, identiques à l'export, et les dates sans fuseau sont refusées.
5. **Réglages de connexion** : WAL, `synchronous=NORMAL`, clés étrangères actives,
   `busy_timeout` de 5 s. Migrations en mode batch (SQLite), clés étrangères désactivées
   pendant la migration puis contrôlées par `foreign_key_check`.
6. **Sauvegarde avant migration** : toute base existante en retard est copiée à chaud par l'API
   de sauvegarde SQLite dans `sauvegardes/avant-migration/`. Le crochet est paramétrable :
   l'étape 1.7 le remplacera par un vrai point de sauvegarde Git.
7. **Magasin d'objets** `objets/sha256/ab/cdef…` : écriture atomique (fichier temporaire puis
   renommage), dédoublonnage naturel, vérification par recalcul de l'empreinte. Les tables
   ne gardent que l'empreinte, déclarée dans la table `objet` et contrôlée par clé étrangère.
8. **Fondations de l'export** : JSON canonique (clés triées, UTF-8, LF), JSON Lines trié par
   id, sélection incrémentale par `modifie_le` à borne inclusive (horloge à paliers de Windows),
   écriture seulement si le contenu change pour que Git ne voie que les vrais changements.

## Conséquences

- L'étape 1.7 n'a plus qu'à parcourir les tables, écrire l'arborescence de la section 5.4,
  committer avec dulwich et remplacer le crochet d'avant-migration.
- Toute évolution de schéma passe par une nouvelle révision Alembic ; un test vérifie que le
  schéma migré est identique aux modèles, un autre que tout est réversible.
- Les identifiants sont attribués à l'insertion (`flush`) : créer une entité liée demande un
  `flush` préalable, ou un id fourni explicitement avec `nouvel_ulid()`.
