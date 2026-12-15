# ADR 0080 : cookies `Secure` en HTTPS, relève GitHub tolérante aux limites, socle des magasins SQLite

- Statut : proposée
- Date : 2026-12-15
- Issue : #123 (dette technique relevée par l'analyse du 15 décembre)

## Contexte

L'analyse du 15 décembre (`travaux/analyse/bugs-optimisations.md`) a relevé de la dette sans
bug visible. Trois points changent un comportement observable et sont consignés ici ; les
autres (code mort, caches protégés par un verrou, tâches de vérification gardées) n'en
changent aucun.

1. **Cookies de session et d'invitation.** L'ADR 0038 a posé `Secure=False` en dur parce que
   l'interface était servie en HTTP sur 127.0.0.1, en prévoyant le drapeau pour une écoute
   réseau en HTTPS. Or l'interface est déjà jointe en HTTPS par un mandataire TLS posé sur la
   machine (Caddy, Tailscale Serve…), ce que WebAuthn exige hors `localhost` : le cookie de
   session y partait sans le drapeau, donc un navigateur pouvait le renvoyer sur une
   connexion en clair vers le même hôte.
2. **Relève GitHub (ADR 0071).** GitHub répond `403` aussi bien pour un jeton sans droit que
   pour une limite de débit (primaire : `X-RateLimit-Remaining: 0` ; secondaire :
   `Retry-After`). Tout `403` devenait `ErreurConfiguration`, signalée comme une erreur de
   réglage. Seule la première page (50 issues) était lue.
3. **Transactions SQLite.** Six magasins (bus, coordination, compétences, contrôle, kanban,
   ressources) recopiaient le même réglage de transactions (`BEGIN IMMEDIATE` pour écrire,
   `BEGIN DEFERRED` pour lire), avec le risque d'une correction faite dans un seul.

## Décision

1. Les cookies `estran_session` et d'invitation portent `Secure` dès que la requête qui les
   pose est en HTTPS (`cookie_securise(request)`, schéma de l'URL vu par uvicorn ; derrière un
   mandataire, uvicorn reprend `X-Forwarded-Proto` des seules adresses de
   `FORWARDED_ALLOW_IPS`, 127.0.0.1 par défaut). En HTTP local, rien ne
   change : un cookie `Secure` n'y serait jamais renvoyé.
2. Un `429`, ou un `403` avec `Retry-After`, `X-RateLimit-Remaining: 0` ou un message
   « rate limit », devient `ErreurTemporaire` : la relève réessaie au tour suivant, sans
   alerte de configuration. Les autres `401/403/404` restent `ErreurConfiguration`. Les issues
   sont lues par pages de 100, jusqu'à une page incomplète ou 10 pages (1 000 issues).
3. `estran.persistance.magasin.MagasinSQLite` porte une seule copie du réglage (`_executer`
   en `IMMEDIATE`, `_executer_lecture` en `DEFERRED`) ; les six magasins en héritent. Le
   registre de coordination, qui ouvrait tout en `IMMEDIATE`, garde ce comportement en
   n'utilisant que `_executer`. Le journal de boucle et les magasins de mémoire restent sur
   les transactions du pilote : les passer en `BEGIN` explicite changerait leurs verrous, ce
   qui mérite un essai d'endurance à part.

## Conséquences

- Accès réseau : le cookie de session ne peut plus partir en clair. Une installation qui
  terminerait le TLS sur un mandataire non déclaré de confiance verrait `http` et poserait le
  cookie sans `Secure`, comme avant.
- Une limite de débit GitHub n'apparaît plus comme une erreur de réglage du déclencheur.
- Une correction des transactions se fait en un seul endroit.
