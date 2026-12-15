# ADR 0079 : rétention et compression des points de reprise

- Statut : proposée
- Date : 2026-12-15

## Contexte

L'analyse du 15 décembre (`travaux/analyse/bugs-optimisations.md`, constat B3) a montré que
la boucle écrit un point de reprise à chaque tour (`BoucleAgentique._point`), et à chaque
relance. Chaque point dépose **tout** le contexte de la boucle (`_Etat.vers_dict()`, messages
compris) en JSON dans le magasin d'objets, et rien ne retirait jamais ni les points ni leurs
objets. Pour une carte de 30 tours dont le contexte monte vers 100 000 tokens, cela fait de
l'ordre de 5 Mo ; quelques centaines de cartes par mois font des Go.

Conséquences : usure de la carte SD du Raspberry Pi, et chaque point présent au moment d'un
point de sauvegarde part en objet Git LFS (`archive/sha256/…`) vers le dépôt distant, dont le
quota gratuit sur GitHub est de 1 Go. Or la reprise n'utilise que le **dernier** point
(`dernier_point`).

## Décision

1. **Rétention par boucle.** Après chaque point écrit, une boucle en cours ne garde que ses
   **2** derniers points (`GARDER_POINTS_OUVERTE`) : le dernier sert à reprendre, le
   précédent couvre un crash pendant l'écriture du suivant. À la clôture, la boucle n'en garde
   qu'**un** (`GARDER_POINTS_CLOSE`), pour les évaluations et l'affichage.
2. **Objets orphelins retirés.** Le contexte d'un point retiré quitte la table `objet` s'il
   n'est plus référencé dans la base de l'agent (points, tours, reçus, résultats d'actions)
   et s'il est de nature `point_reprise` : les points de sauvegarde suivants ne l'exportent
   plus. Le fichier, lui, n'est effacé du magasin qu'**une heure plus tard**
   (`DELAI_EFFACEMENT_S`) et jamais si la transaction est annulée : un point de sauvegarde
   copie les bases pendant une pause puis lit les objets qu'elles citent, et un effacement
   immédiat lui retirait un objet entre les deux (vu dans l'essai d'endurance). Les
   effacements en attente sont gardés en mémoire : un redémarrage les oublie, ce qui laisse
   quelques fichiers sans référence (place perdue bornée), jamais un objet manquant. Le
   contexte contient l'heure de début de la boucle, donc un même objet ne peut pas être
   partagé avec la boucle d'un autre agent.
3. **Compression.** Le contexte est compressé avec zlib (niveau 6) avant dépôt, type
   `application/json+zlib`. À la lecture, un objet qui commence par l'octet `0x78` est
   décompressé ; un JSON ne commence jamais par lui, donc les points écrits avant restent
   lisibles.
4. **Élagage au démarrage.** Au démarrage de l'agent, `JournalBoucleSQLite.elaguer_points()`
   applique la même règle à toutes les boucles existantes (2 pour une boucle en cours, 1 pour
   une boucle close). Un échec est journalisé et n'empêche jamais l'agent de démarrer.

## Conséquences

- Le disque occupé par les points ne croît plus avec le nombre de tours : au plus 2 contextes
  compressés par boucle en cours, 1 par boucle close.
- Les points de sauvegarde Git déjà faits gardent leurs objets dans `.git/lfs/objects` :
  restaurer un ancien point de sauvegarde reste possible.
- On perd l'historique tour par tour du contexte complet. Les messages de chaque tour restent
  dans la table `tour` (inchangée), et le journal d'actions aussi.
- Pas de migration de schéma.
