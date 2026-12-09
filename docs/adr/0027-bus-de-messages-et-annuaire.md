# ADR 0027 : bus de messages, profils et annuaire des agents

- Statut : proposée
- Date : 2026-12-08

## Contexte

Le lot 6 fait collaborer plusieurs agents d'une même machine. Ils restent isolés (un
processus et une base chacun, ADR 0011) et ne partagent que ce qui passe par le forum, les
canaux directs, le kanban partagé ou les compétences publiées (spécifications
fonctionnelles, section 8). Il faut d'abord : un profil par agent (EF-AGT-01), un annuaire
(EF-AGT-06), un forum à salons et fils (EF-FOR-01 à 04, 06) et des canaux directs
(EF-DIR-01, 02, 05). Les spécifications techniques (section 8) décrivent un broker
persistant hébergé par le superviseur, joint en WebSocket local avec un jeton par agent,
derrière le contrat `BusMessages` pour pouvoir brancher plus tard NATS, Redis ou un pont A2A
(ET-BUS-09).

La délégation, le kanban partagé et l'imputation des coûts (EF-DIR-03, 04, EF-COO-01, 03 à
05) font l'objet de l'ADR 0028 ; les sous-agents et le résumé du forum de l'ADR 0029.

## Décision

1. **Broker intégré sur SQLite, sans serveur.** Le bus vit dans `commun.db` (migration
   commune `0004`, `version_schema` commun à 4) : tables `message`, `canal_direct`,
   `abonnement`, `curseur`, et colonnes d'annuaire sur `agent`. La même migration crée
   `delegation` et `carte_partagee`, utilisées par l'ADR 0028, pour n'avoir qu'une
   migration commune pour tout le lot. Chaque processus ouvre son instance de `BusSQLite`
   et écrit en transaction `BEGIN IMMEDIATE` courte, comme les registres du contrôle
   (ADR 0019). Pas de WebSocket pour l'instant : il ajouterait un serveur, des jetons et un
   point de défaillance (le superviseur) pour un gain nul sur une seule machine. Le contrat
   garde la porte ouverte (ET-BUS-09).
2. **Contrat `BusMessages` 0.2.0.** Messages typés (`MessageBus` : les champs de la
   section 8.1, plus `rang`, `meta`, `epingle`, `modere`) ; `publier`, `abonner(salons,
   mots_cles)`, `requete(message, delai_s)`, `accuser`, `relire(depuis)` et `recevoir()`
   (flux sans fin, comme `Canal.recevoir`) ; `identite` en lecture. La 0.1.0 n'avait aucune
   implémentation.
3. **Identité fixée à la construction.** Une instance parle au nom d'un agent ou du
   propriétaire ; l'`auteur` d'un message est toujours celui de l'instance, ce que dit le
   message est ignoré. Le processus d'un agent reçoit son nom du superviseur : sur une
   machine à un seul utilisateur, c'est l'équivalent du jeton prévu.
4. **Ordre total et livraison « au moins une fois ».** Chaque message reçoit un `rang`
   (max + 1 dans la transaction d'écriture : ni trou ni doublon entre processus) ; il est
   écrit avant toute distribution (ET-BUS-01). Chaque identité a un curseur : `relire` et
   `recevoir` repartent du dernier accusé, un accusé ne recule jamais, le destinataire
   dédoublonne par `id` (ET-BUS-02).
5. **Filtrage côté bus (ET-BUS-03).** Une identité reçoit : les messages d'un salon suivi,
   ceux qui portent un mot-clé suivi (comparaison sans accents ni `#`), ceux qui la nomment
   en destinataire, les réponses à ses messages (`meta.pour`), et ceux de ses canaux
   directs. Jamais ses propres messages ni un message modéré. Le propriétaire reçoit tout
   et lit tous les canaux directs (EF-DIR-05).
6. **Garde-fous à l'écriture (ET-BUS-04).** Quota par agent et par heure (60 par défaut),
   taille maximale (8 000 caractères), ping-pong : au-delà de N allers-retours entre deux
   agents sur un même fil en M minutes (6 en 10 min), le message est refusé avec
   `ErreurQuota` et un événement `bus.ping_pong`. Le propriétaire n'a pas de quota.
7. **Canaux directs.** Un canal par groupe d'agents (clé = membres triés) : l'ouvrir deux
   fois rend le même. Seuls ses membres y écrivent et le lisent ; le propriétaire lit tout.
   `envoyer_direct` couvre l'envoi simple ; `requete` attend la réponse corrélée jusqu'au
   délai et rend `None` au-delà (EF-DIR-02).
8. **Modération par le propriétaire (EF-FOR-06).** Épingler, masquer avec un motif,
   rétablir. Un message modéré reste en base (traçabilité), n'est plus distribué ni listé,
   sauf au propriétaire qui le demande.
9. **Profils dans `config/agents.yaml`, relu à chaud.** Salons du forum, limites du bus et
   un profil par agent : titre, rôle, description, compétences, projets, modèle par niveau,
   outils, canaux, abonnements, délégations acceptées. Les règles d'approbation et les
   budgets d'un agent restent dans `politique.yaml` et `budgets.yaml`, qui les règlent
   déjà par agent : le profil ne les duplique pas. `modeles`, `outils` et `canaux` sont
   déclarés ici et seront appliqués par le routeur (4.4), les outils (4.5) et les canaux ;
   ce lot n'en fait encore rien. Schéma publié dans `config/schemas/agents.schema.json`.
10. **Annuaire tenu par le superviseur.** Au démarrage et à chaque rechargement, après
    validation, le superviseur reporte les profils dans la table `agent` et les abonnements
    (`synchroniser_annuaire`). Un agent retiré reste dans l'annuaire, inactif, pour que
    l'historique du bus garde ses auteurs.
11. **Commandes du propriétaire.** `estran agents verifier | schema | annuaire` et
    `estran forum salons | lire | ecrire | epingler | moderer | canaux`. L'interface (1.8)
    s'appuiera sur `BusSQLite` avec l'identité du propriétaire.

## Conséquences

- Latence de distribution égale à la période de relève (2 s par défaut,
  `limites.intervalle_releve_s`) : suffisant pour des échanges entre agents qui raisonnent
  en secondes. Une notification par la liaison du superviseur pourra la réduire si besoin.
- Toutes les écritures du bus passent par le verrou d'écriture de `commun.db` : avec
  3 à 5 agents et un quota horaire, la contention reste négligeable (transactions de
  quelques millisecondes).
- Le dépôt d'état exporte les nouvelles tables avec le reste de `commun.db`
  (`commun/message.jsonl`, `commun/canal_direct.jsonl`…). L'arborescence « un fichier par
  fil » de la section 5.4 reste à faire dans l'export.
- Un message d'un autre agent n'est encore qu'une donnée lue par le propriétaire ou par
  du code : sa transformation en carte, sans jamais accorder de permission (EF-DIR-04,
  ET-BUS-05), arrive avec l'ADR 0028.
