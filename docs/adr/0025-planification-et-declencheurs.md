# ADR 0025 : planification, déclencheurs, file d'entrée et réservations

- Statut : proposée
- Date : 2026-12-09

## Contexte

L'étape 4.6 couvre la section PLA des spécifications fonctionnelles : déclencheurs cron,
intervalle, webhook entrant, modification de fichier et message reçu (EF-PLA-01), carte créée
depuis un modèle paramétrable (EF-PLA-02), choix de la carte suivante par dépendances,
priorité, échéance, ancienneté et budget (EF-PLA-03), battement de 5 min qui réveille l'agent
(EF-PLA-04), boucles simultanées paramétrables (EF-PLA-05), et l'affichage du coût mensuel de
chaque tâche planifiée (EF-BUD-05). Les spécifications techniques proposent « ordonnanceur
interne + bibliothèque cron (APScheduler ou équivalent) » et watchfiles. Contraintes : tout
gratuit, Windows, macOS, Linux et Raspberry Pi, reprise exacte après un crash, plusieurs
processus (superviseur, agents, API, CLI) sur les mêmes bases.

## Décision

1. **Un seul planificateur, dans le superviseur.** Il tient déjà le verrou d'unicité de la
   machine, relève les canaux et pilote les agents : il crée la carte directement dans
   `agent.db` de l'agent visé, puis lui envoie `reveiller`. Pas d'APScheduler : son stockage
   persistant et ses exécuteurs feraient double emploi avec le kanban, et la planification
   tient en un tour de scrutation (15 s par défaut) qui dort jusqu'à la prochaine échéance.
2. **`planification.yaml` relu à chaud** (signature du fichier à chaque tour ; une
   configuration invalide garde l'ancienne). Une définition modifiée (empreinte SHA-256)
   repart de zéro : calendrier recalculé, compteurs conservés.
3. **File d'entrée** (`entree_planification`, `commun.db`) : tout événement extérieur
   (webhook, message, déclenchement manuel par la CLI ou l'API, plus tard forum et canal
   direct du lot 6) y est déposé avant de devenir une carte. Il survit à un redémarrage, et
   n'importe quel processus peut déposer. Statuts : attente, traitée, ignorée, erreur.
4. **Réservation avant création** (`declenchement`, clé unique `(declencheur, cle)`) : la clé
   est l'échéance, l'id de l'entrée, ou le compteur et l'empreinte de l'état des fichiers.
   L'id de la réservation devient celui de la carte : un crash entre réservation et création,
   ou entre création et confirmation, est repris au tour suivant sans doublon.
5. **Garde-fous des déclencheurs périodiques** (`cron`, `intervalle`, `fichier`) : pas de
   nouvelle carte tant que la précédente n'est ni terminée ni annulée (`chevauchement`,
   réglable ; les événements sont `autoriser` par défaut pour ne rien perdre), ni quand un
   plafond de période du `GardienBudgets` touche l'agent ou le projet ; une seule carte de
   rattrapage après un arrêt (`rattrapage`). Un déclenchement manuel passe outre.
6. **Données extérieures balisées** : le modèle de carte n'accepte que des champs
   `{nom}`/`{donnees.a.b}` remplacés par une expression régulière (pas de `str.format`, qui
   ouvrirait les attributs des objets) ; le contenu reçu est recopié dans un bloc JSON
   annoncé comme donnée, jamais comme consigne (ET-BUS-05), tronqué à 4 000 caractères.
7. **Webhooks** : serveur HTTP minimal sur `asyncio` (bibliothèque standard), désactivé par
   défaut, sur la boucle locale ; signature HMAC-SHA256 obligatoire (`X-Estran-Signature` ou
   `X-Hub-Signature-256`, compatible GitHub), comparée en temps constant ; corps borné et lu
   avec délai. L'API locale de l'étape 1.8 n'accepte que les noms d'hôte locaux et l'en-tête
   `X-Estran` : elle sert la liste (`GET /api/planification`) et le déclenchement manuel,
   pas les webhooks venus d'ailleurs. Pour Internet : mandataire inverse ou tunnel.
8. **Fichiers par scrutation** (date de modification et taille, 10 000 fichiers au plus) et
   non watchfiles : identique sur les trois systèmes et sur les partages réseau, sans
   dépendance compilée ; la latence de 15 s convient à des cartes. Le premier passage fixe
   l'état de référence sans carte.
9. **Messages** : le centre de contrôle propose d'abord tout texte libre (hors commande) au
   planificateur ; un déclencheur `message` dont le motif correspond le prend, sinon le texte
   va à l'agent comme avant (EF-HUM-08). `/declencheurs` liste tâches, échéances et coûts.
10. **Ordonnanceur et agents** : `prendre_prochaine` trie par priorité, puis échéance la plus
    proche (cartes sans échéance après), rang et ancienneté (EF-PLA-03) ; le budget reste
    vérifié par la boucle au démarrage. Le planificateur réveille chaque agent toutes les
    `reveil_s` (300 s, EF-PLA-04) et dès qu'une carte est créée. `boucle.boucles_simultanees`
    (1 par défaut, 8 au plus) fait tourner autant de boucles dans le processus de l'agent,
    chacune sur sa carte verrouillée ; un rechargement de configuration attend qu'aucune ne
    soit en cours (EF-PLA-05).
11. **Contrat `RegistrePlanification` 0.1.0**, implémenté sur `commun.db` (migration commune
    `0005`, tables `entree_planification`, `declenchement`, `etat_declencheur`). Ces tables
    partent dans le dépôt d'état comme les autres : un point de sauvegarde restaure aussi les
    calendriers.

## Conséquences

- Aucune dépendance nouvelle hors `tzdata` sous Windows (fuseaux nommés).
- Un webhook ou un message reçu pendant que le superviseur est arrêté est perdu côté
  émetteur (pas de serveur) ; une fois déposé, il ne l'est plus.
- Changer l'hôte ou le port des webhooks demande de relancer le superviseur.
- La surveillance de fichiers coûte une lecture du dossier par tour : à garder sur des
  dossiers de taille raisonnable.
