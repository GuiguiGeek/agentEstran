# ADR 0032 : corrections de la recette du lot 1 (points automatiques, boucles orphelines)

- Statut : proposée
- Date : 2026-12-09

## Contexte

La recette du lot 1 (étape 1.10, rapport dans [docs/recette/lot-1.md](../recette/lot-1.md))
a confronté le code aux spécifications et l'a soumis à une injection de pannes systématique.
Trois écarts demandaient une décision :

1. **Aucun point de sauvegarde automatique.** EF-SAV-02 exige un point à la fin de chaque
   carte, chaque jour, avant une migration et avant une suppression en masse ; la section
   `sauvegardes:` d'`estran.yaml` existait, mais rien ne la lisait. Seule la migration créait
   un point. EF-MOD-08 et ET-CFG-03 (toute modification de configuration historisée et
   réversible par un commit du dépôt d'état) n'étaient pas tenues non plus.
2. **Carte terminée sans reçu après une panne.** Une panne entre la conclusion de la
   validation (carte « Terminé ») et la clôture de la boucle laissait la boucle ouverte pour
   toujours et la carte sans reçu (EF-KAN-08) : l'ordonnanceur ne reprend jamais une carte
   terminée. Même chose pour une carte annulée pendant qu'une boucle était ouverte.
3. **Points de sauvegarde absents de l'interface** (EF-SAV-03 : créer un point nommé en un
   clic ; EF-SAV-04 : lister et comparer).

## Décision

1. **Le superviseur crée les points automatiques** (`modules/superviseur/points_auto.py`).
   C'est le seul processus qui voit tous les agents et qui possède le dossier de données ;
   les agents n'ont pas à connaître le dépôt d'état. `PointsAutomatiques` est un puits du bus
   d'événements du superviseur, qui reçoit déjà la télémétrie de ses agents :
   - `boucle.recu` d'une boucle terminée, échouée, interrompue ou abandonnée : point
     « fin de carte » portant l'agent et la carte ;
   - `superviseur.config` réussi : point « configuration » (ET-CFG-03) ; une configuration
     refusée ne crée rien ;
   - périodique toutes les `sauvegardes.intervalle_minutes` (60 par défaut, donc au moins un
     par jour) quand aucun autre point n'a été créé entre-temps.

   `recevoir` ne fait que poser une demande (un puits ne bloque jamais, ET-OBS-02) ; les
   demandes arrivées pendant une création sont regroupées en un seul point. La création se
   fait dans un fil, un échec est journalisé et signalé (`sauvegarde.automatique` en erreur)
   sans jamais arrêter la supervision. `sauvegardes.automatiques: false` coupe tout.
   Quand la télémétrie est coupée, l'agent transmet quand même `boucle.recu` au superviseur
   (`EVENEMENTS_ESSENTIELS`).

2. **La boucle achève ses boucles orphelines au démarrage.** Au premier appel de
   `executer_une_carte`, `BoucleAgentique.achever_orphelines` parcourt les boucles encore
   « en cours » ; celles dont la carte est terminée sont curées si besoin puis closes avec
   leur reçu, d'après le verdict du dernier point de reprise ; celles dont la carte est
   annulée sont closes « abandonnée ». Le contrat `JournalBoucle` passe en **0.2.0** avec
   `boucles_ouvertes()`. Changer l'ordre (clore avant de conclure) aurait été pire : une panne
   entre les deux aurait fait refaire toute la carte.

3. **API et page « Sauvegardes ».** `GET|POST /api/sauvegardes` et
   `GET /api/sauvegardes/comparer` (écriture protégée par l'en-tête `X-Estran` comme le
   reste), page web qui liste les points (date, nom, origine, agent, carte, résumé), crée un
   point nommé et compare deux points. La restauration reste en ligne de commande : elle
   exige les agents arrêtés, et un bouton mérite l'assistant prévu au lot 5.

4. **Outillage de recette conservé dans le dépôt** : injection de pannes à chaque point de la
   boucle (`tests/recette/`), matrice de traçabilité générée (`evals/tracabilite.py` depuis
   `docs/exigences/exigences.yaml`, ET-QUA-06) avec un test qui refuse tout nouvel écart non
   documenté au lot 1, prototype de mesures de performance (`evals/performance/mesurer.py`).

## Conséquences

- Le dépôt d'état reçoit un commit par carte conclue : pour des milliers de cartes par jour,
  le regroupement des demandes limite la cadence au temps de création d'un point (moins d'une
  seconde mesurée). Si cela devient trop, un intervalle minimal entre points de fin de carte
  sera ajouté.
- Les points « fin de carte » dépendent du relais des événements des agents : un événement
  écarté sous forte charge (file pleine) est rattrapé par le point périodique.
- Les autres implémentations de `JournalBoucle` (aucune à ce jour) doivent ajouter
  `boucles_ouvertes`.
- Restent ouverts au lot 1 : EF-VER-07 (liaison GitHub depuis l'interface), EF-PLT-02 (avec
  les outils, étape 4.5), EF-ACC-06 (avec les graphiques, lot 5), et l'endurance de 72 h.
