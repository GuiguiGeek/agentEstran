# ADR 0042 : migration entre machines et verrous d'instance au lancement

- Statut : proposée
- Date : 2026-12-09

## Contexte

EF-MIG-01 à 05 : « Restaurer depuis un dépôt » doit cloner le dépôt d'état, importer les
données, demander les secrets manquants et reconstruire les index ; une migration doit
fonctionner entre plateformes (Windows vers Raspberry Pi), les chemins locaux étant
réassociés ; un export porte sa version de format et un import plus ancien applique les
migrations ; un contrôle d'intégrité compare comptes et empreintes ; deux machines ne doivent
pas faire tourner le même agent. EF-INS-08 : la désinstallation propose d'exporter les
données. L'ADR 0012 a fourni la restauration (import, migrations, contrôle par réexport) et
le verrou d'instance, mais le superviseur ne prenait pas ce verrou, et les index RAG
n'avaient pas de définition de source à rejouer.

## Décision

1. **Récupérer** (`migration_machine.recuperer`) depuis une adresse https (GitHub privé), un
   dossier, ou une archive `.zip` d'export : clone dulwich, objets LFS de tout l'historique
   (n'importe quel point doit pouvoir être restauré), déchiffrement du miroir si besoin
   (phrase demandée, ADR 0041). Échec = rien laissé sur le disque.
2. **Analyser sans rien changer** (`MigrationMachine.analyser`) : point choisi (le plus
   récent par défaut), version du format et d'Estran, machine et système d'origine, agents ;
   **secrets** nommés par la configuration (clés `secret` et `secret_*`) et absents du coffre
   d'ici ; **chemins absolus** introuvables ici, lus dans `config/*.yaml` et dans les
   dossiers autorisés des projets du kanban, groupés par préfixe ; un chemin sous le dossier
   personnel d'origine (`C:\Users\x`, `/Users/x`, `/home/x`) est proposé sous le dossier
   personnel d'ici ; **verrous** d'une autre machine, valides ou expirés. L'analyse est
   sérialisable : l'assistant d'installation (étape suivante) l'affiche telle quelle.
3. **Importer** (`MigrationMachine.importer`) : refus si le format est plus récent que ce
   qu'Estran sait lire (mettre Estran à jour d'abord) ; refus si un agent tourne encore
   ailleurs (verrou valide : attendre la fin du bail de 10 minutes) ; verrou expiré repris
   seulement sur confirmation explicite. Puis : secrets saisis rangés au coffre, restauration
   du point **avec sa configuration** (migrations de schéma et contrôle d'intégrité par
   réexport de l'ADR 0012), réassociation des chemins, reprise des verrous confirmés, point
   « après migration ». La liste des index à reconstruire est rendue.
4. **Réassociation des chemins** sans perdre la mise en forme : dans les YAML, chaque
   occurrence d'un ancien préfixe (forme simple ou entre guillemets doubles, barres doublées)
   est remplacée jusqu'à la fin du chemin, séparateurs convertis au style de la cible ;
   commentaires et guillemets intacts. Comparaison insensible à la casse pour un préfixe
   Windows. Dans `agent.db`, `projet.dossiers_autorises` est réécrit.
5. **Sources RAG déclarées** : `estran rag indexer` inscrit sa source dans
   `config/sources.yaml` (agent, nom, type, cible), qui voyage avec la configuration et dont
   les chemins sont réassociés comme les autres. `estran rag reconstruire` revectorise la
   mémoire (`MemoireSQLite.revectoriser`) et réindexe chaque source ; une source en erreur
   n'arrête pas les autres, un modèle d'embedding absent est signalé avec la commande à
   lancer. L'import en ligne de commande enchaîne la reconstruction (`--sans-index` pour la
   différer).
6. **Verrous d'instance au lancement** (ET-SAV-05) : le superviseur prend le verrou de chaque
   agent avant de lancer son processus (`LanceurVerrouille`), le renouvelle toutes les
   3 minutes et le libère à l'arrêt. Un verrou valide d'une autre machine empêche le
   lancement (le superviseur réessaie avec son délai croissant, jusqu'à la fin du bail) ; un
   verrou expiré d'une autre machine attend `estran migration reprendre <agent>`. Le verrou
   voyage avec chaque point et chaque envoi au distant.
7. **Export pour la désinstallation** (`exporter_archive`, `estran migration exporter
   --sortie F`) : point complet, puis `.zip` du dépôt d'état avec son `.git` et ses objets
   LFS, sans coffre ni état propre à la machine (correspondances du miroir, verrous de
   travail). L'application de bureau l'appelle à la désinstallation (ADR 0044-0045).

## Conséquences

- Ligne de commande : `estran migration cloner | analyser [--json] | importer [--chemin
  A=N]... [--propositions] [--reprendre-verrous] [--oui] [--sans-index] | exporter --sortie
  F | reprendre AGENT`, et `estran rag reconstruire [--agent NOM | --tous]`.
- L'assistant de premier lancement (« Restaurer depuis un dépôt », EF-MIG-01) s'appuie sur
  `recuperer`, `analyser` et `importer` ; il vient avec l'assistant web (ADR 0043).
- Une source RAG indexée avant ce changement n'est pas dans `sources.yaml` : la réindexer
  une fois l'y inscrit.
- Les chemins écrits ailleurs que dans la configuration et les projets (texte des cartes,
  souvenirs) ne sont pas réécrits : ce sont des données, pas des réglages.
