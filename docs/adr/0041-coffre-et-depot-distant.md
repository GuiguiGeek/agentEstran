# ADR 0041 : coffre des secrets, dépôt distant et miroir chiffré

- Statut : proposée
- Date : 2026-12-09

## Contexte

EF-VER-07 demande de relier le dépôt d'état à un dépôt GitHub privé depuis l'interface et de
choisir la fréquence d'envoi ; ET-VER-06 veut un jeton à portée limitée rangé dans le coffre ;
EF-VER-06 (DEVRAIT) et ET-VER-05 veulent la mémoire, la bible et les archives chiffrées avant
l'envoi, chiffrement actif par défaut pour GitHub, avec une phrase de récupération. Jusqu'ici
les secrets ne se lisaient que dans les variables d'environnement (ET-SEC-01 non tenue) et la
migration passait par une copie à la main du dossier `etat-estran` (ADR 0012). La migration
entre machines (ADR 0042) a besoin des trois : coffre, envoi, clonage.

## Décision

1. **Coffre** (`estran.modules.coffre`, contrat `Coffre` 0.1.0) : lecture dans l'ordre
   variable d'environnement (développement, CI, conteneurs), trousseau du système par
   `keyring` (Gestionnaire d'identification Windows, Trousseau macOS, Secret Service), puis
   `<données>/coffre.json` en droits 0600, repli des machines sans trousseau (Raspberry Pi
   sans écran, VPS). Écriture au trousseau s'il est utilisable, sinon au fichier ; un
   « trousseau » `keyring` de repli (échec, nul) n'est pas utilisé. `COFFRE_ESTRAN=fichier`
   force le fichier (tests, conteneurs). Le superviseur, les agents et l'interface installent
   le coffre de leur dossier de données ; les lecteurs existants (`lire_secret`,
   `secret_depuis_environnement`) passent par lui sans changer d'appelants. Les noms de
   variables propres à Estran évitent le préfixe `ESTRAN_`, réservé aux surcharges de
   `estran.yaml`.
2. **Distant** : dépôt GitHub privé en `https://` (jeton à grain fin limité au dépôt,
   utilisateur `x-access-token`) ou simple dossier (disque externe, NAS), qui sert aussi à
   migrer sans compte en ligne. Ni SSH ni `http://` (jeton en clair), ni identifiant dans
   l'adresse. Pour GitHub, l'API vérifie que le dépôt existe, est **privé** et accepte
   l'écriture ; un dépôt public est refusé avec la marche à suivre (EF-INS-06).
3. **Transport par dulwich** (`send_pack`, `fetch`), sans binaire Git, comme l'ADR 0012.
   Avance rapide seulement : si le distant contient des points absents d'ici (autre machine),
   l'envoi est refusé, jamais écrasé ; une étiquette `sauvegarde/*` ne se réécrit jamais.
4. **Git LFS par l'API batch**, client maison sur `httpx` (transfert « basic », vérification
   si demandée) ; pour un dossier, les objets vont dans `<distant>/lfs/objects`. Les objets
   partent **avant** les références, pour qu'aucune référence distante ne désigne un objet
   absent ; seuls les commits que le distant n'a pas sont parcourus.
5. **Miroir chiffré** plutôt qu'un filtre Git : l'historique local reste lisible (le
   propriétaire peut le parcourir), seul un miroir quitte la machine. AES-SIV (RFC 5297,
   `cryptography`, clé de 32 octets) est **déterministe** : un même contenu au même chemin
   donne le même chiffré, donc le miroir d'un point déjà envoyé ne change pas, l'envoi reste
   incrémental, et la traduction inverse redonne **exactement** les commits d'origine (mêmes
   identifiants), ce qui permet à une machine restaurée de continuer le même historique
   distant. Sont chiffrés le contenu de `agents/*/memoire/`, `agents/*/bible/` et les objets
   de `archive/` (le pointeur LFS du miroir désigne l'objet chiffré, qui porte la taille
   déclarée d'origine) ; le chemin sert de donnée associée. Restent en clair : noms de
   fichiers, kanban, configuration (sans secrets), assets. La contrepartie connue du
   déterminisme : on voit qu'un fichier chiffré a changé, pas ce qu'il contient. Un fichier
   `.estran-chiffrement` à la racine du miroir porte le format et l'empreinte de la clé, pour
   demander la phrase au clonage et refuser une mauvaise phrase avec un message clair.
6. **Phrase de récupération** : la clé en base 32, treize groupes de quatre caractères et un
   groupe de contrôle qui détecte une faute de frappe ; montrée une seule fois à la liaison,
   puis à la demande (interface authentifiée, `estran depot cle`). Elle se saisit sur la
   nouvelle machine.
7. **Réglages** dans `<données>/distant.json` (adresse, fréquence, chiffrement) : propres à la
   machine et écrits sans réécrire `estran.yaml` (dont les commentaires seraient perdus) ;
   `depot_etat` y garde les valeurs initiales. Jeton et clé restent au coffre.
8. **Fréquence** `apres_point`, `horaire`, `quotidienne` (défaut), `manuelle`. Le superviseur
   relit les réglages chaque minute et envoie quand c'est dû et qu'un nouveau point existe
   (tête locale différente de la dernière envoyée). Un échec est journalisé et signalé
   (`depot.synchronisation`), jamais bloquant ; l'envoi suivant reprend.
9. **Interface** : section « Dépôt distant » de la page Sauvegardes (adresse, jeton en champ
   masqué, fréquence, chiffrement, envoyer maintenant, phrase de récupération, ne plus
   envoyer) ; API `GET|PUT|DELETE /api/depot`, `POST /api/depot/synchroniser`,
   `POST /api/depot/cle`. Ligne de commande `estran depot relier|etat|synchroniser|delier|cle`.

## Conséquences

- Écart EF-VER-07 de la recette du lot 1 fermé.
- Dépendances ajoutées : `keyring` (MIT) et `cryptography` (déjà présente par LiteLLM,
  désormais déclarée). Aucune n'exige de service payant ; GitHub LFS reste dans le quota
  gratuit pour un état d'agent ordinaire, et un dossier n'a aucun quota.
- Changer de clé (nouvelle liaison sans clé au coffre) réécrit tout le miroir : le distant
  refusera l'envoi (historique différent). Il faut alors un nouveau dépôt distant.
- Deux machines qui envoient au même distant : la seconde est refusée tant qu'elle n'a pas
  restauré l'état de la première (ADR 0042).
