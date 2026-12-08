# ADR 0011 : superviseur, processus d'agents et liaison par flux standard

- Statut : proposée
- Date : 2026-12-08

## Contexte

L'étape 1.6 doit livrer la commande `estran superviseur`, lancée par le démarrage automatique
(étape 1.9). Les spécifications techniques demandent un superviseur par machine (2.1), un
processus par agent redémarré sans toucher aux autres, un crash détecté en moins de 10 s puis
suivi d'une reprise (ET-ARC-02), un arrêt propre (ET-ARC-03), un rechargement transactionnel
de la configuration (ET-CFG-02) et l'état de chaque module maintenu par le superviseur
(ET-OBS-08). La boucle (ADR 0008) attend du superviseur qu'il espace les relances quand il
n'y a rien à faire ou que les modèles sont indisponibles, et qu'il suspende l'agent après un
coupe-circuit (EF-HUM-09).

La spécification prévoit un WebSocket local authentifié entre superviseur et agents. Il n'a
de sens qu'avec le broker de messages (lot 6) et l'API locale (étape 1.8).

## Décision

1. **Un processus par agent**, `python -m estran agent <nom>`, lancé avec l'interpréteur du
   superviseur et les mêmes fichiers de configuration. Les agents sont ceux qui ont un
   `agents/<nom>/agent.db` ; les bases sont migrées au démarrage du superviseur. Chaque
   enfant est placé dans son propre groupe de processus (pas de fenêtre de console sous
   Windows) : Ctrl+C vise le superviseur, qui arrête lui-même ses agents.
2. **Liaison par flux standard, un message JSON par ligne** (`estran.core.liaison`). L'agent
   écrit sur sa sortie standard (battement, télémétrie, issue d'un rechargement, suspension,
   fin), le superviseur sur l'entrée standard de l'agent (arrêter, recharger, suspendre,
   reprendre, message du propriétaire). Aucun port, aucun jeton, comportement identique sous
   Windows, Linux et macOS. Dans l'agent, `sys.stdout` est redirigé vers la sortie d'erreur ;
   une ligne qui n'est pas un message est versée au journal. Le WebSocket des spécifications
   remplacera ce transport au lot 6 avec les mêmes messages.
3. **Battement** toutes les 2 s, émis par une tâche indépendante (il continue pendant un long
   appel de modèle). Le superviseur vérifie chaque seconde : processus sorti, ou silence de
   plus de 8 s (agent figé, tué). Détection en moins de 10 s. La boucle reprend à son dernier
   point de reprise ; une carte prise reste verrouillée jusqu'à l'expiration de son bail.
4. **Relance à délai croissant** : 1 s, doublé à chaque crash, plafonné à 5 min, remis à 1 s
   après 60 s de fonctionnement sans incident. Pas de limite au nombre de relances (EF-QUA-01).
5. **Travailleur** (`estran.core.travailleur`) côté agent : enchaîne
   `executer_une_carte` ; rien à faire ou statut `EN_COURS` : attente de 2 s doublée jusqu'à
   30 s, remise au minimum après une carte traitée ; coupe-circuit (`ResultatBoucle` gagne
   `coupe_circuit`) : agent suspendu, plus aucune carte jusqu'à la commande `reprendre` ;
   une interruption pour budget ou erreur permanente ne suspend pas l'agent.
6. **Arrêt propre** (SIGTERM, Ctrl+C, Ctrl+Break sous Windows) : chaque agent reçoit
   `arreter` et dispose de `delai_arret_s` (30 s, sous les 60 s accordés par le service) pour
   finir sa carte ; au-delà, la carte en cours est annulée, ce qui équivaut à un crash dont la
   boucle sait reprendre. Le superviseur termine de force un agent sorti hors délai (5 s de
   marge), puis vide la télémétrie.
7. **Rechargement à chaud** de `modeles.yaml` et `roles.yaml` : le superviseur surveille leur
   date et leur taille toutes les 2 s (et sur SIGHUP), valide la configuration entière, puis
   demande aux agents de l'appliquer au début de leur boucle suivante, jamais au milieu d'une
   carte. Invalide, elle n'est pas transmise : l'erreur est publiée dans l'état et l'ancienne
   reste active ; un agent qui la refuse à son tour garde aussi l'ancienne. `estran.yaml`
   n'est pas rechargé à chaud : sa modification est signalée (« redémarrage requis »).
8. **Un seul superviseur par dossier de données** : verrou du système sur
   `<racine>/superviseur.lock` (`flock`, `msvcrt.locking`), libéré par le système même après
   un crash. Un second superviseur s'arrête avec le code 0, pour que le service ne le relance
   pas en boucle. Ce verrou est distinct du verrou d'instance d'un agent (ET-SAV-05, 1.7).
9. **Télémétrie** : les spans des agents passent par la liaison et sont écrits par le seul
   superviseur dans `telemetrie.db` (un seul écrivain). La file de sortie de l'agent est
   bornée : au-delà, les spans sont écartés, jamais les battements.
10. **État publié** dans `<racine>/superviseur.json` (écriture atomique) : par agent l'état
    (démarrage, actif, inactif, suspendu, arrêt, redémarrage, arrêté), le PID, le dernier
    battement, le nombre de redémarrages, la dernière erreur, le motif de suspension ; l'état
    de la configuration. `estran superviseur --etat` l'affiche ; l'API de l'étape 1.8 le
    servira. Journal dans `<racine>/superviseur.log` (rotation 3 × 1 Mo), sorties d'erreur
    des agents comprises.
11. **Configuration** : section `superviseur:` d'`estran.yaml` (battement, délais de relance,
    d'attente et d'arrêt, période de surveillance).

## Conséquences

- Le noyau (`core/superviseur.py`, `core/travailleur.py`) ne connaît ni les processus ni les
  fichiers : il travaille sur des contrats (`LanceurAgent`, `ProcessusAgent`) et se teste
  avec de faux processus ; `estran.modules.superviseur` fournit l'implémentation locale.
- Suspendre, reprendre ou écrire à un agent n'a pas encore d'entrée utilisateur : les
  commandes existent (`Superviseur.commander`) et seront exposées par l'API (1.8) et les
  canaux (lot 4).
- Pas de limite de débit partagée entre agents ni de broker : lot 6.
- Sous Windows, arrêter la tâche planifiée termine le superviseur sans arrêt propre ; les
  points de reprise rendent ce cas sûr, seul le délai de reprise des cartes (bail) s'allonge.
