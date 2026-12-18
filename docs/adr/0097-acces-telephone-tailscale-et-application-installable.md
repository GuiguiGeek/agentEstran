# ADR 0097 : accès depuis le téléphone par Tailscale et application installable

- Statut : proposée
- Date : 2026-12-18
- Exigences : EF-GUI-02, ET-SEC-06, ET-SEC-07, EF-TDB-07
- Origine : idée 4 de l'analyse du dépôt Cornelius (17 décembre ; idées seulement, aucun code
  repris : sa licence PolyForm Noncommercial est incompatible avec l'Apache 2.0 d'Estran)

## Contexte

L'interface n'écoute que sur l'interface de bouclage (ET-SEC-06). Pour la joindre depuis un
téléphone, il fallait un tunnel SSH ou poser soi-même un mandataire TLS (l'ADR 0080 citait
Tailscale Serve). En pratique, cela ne marchait pas : l'intergiciel de sécurité refusait tout
nom d'hôte autre que `127.0.0.1`, `localhost` et `::1` (protection contre le rebond DNS), donc
une requête relayée par `tailscale serve` sous `<machine>.<tailnet>.ts.net` recevait un 421.
Et les clés d'accès WebAuthn exigent HTTPS avec un nom, ce qu'une adresse du réseau local
n'offre pas.

Tailscale répond aux trois besoins à la fois : un réseau privé entre les appareils de la
personne (aucun port ouvert sur Internet), un nom stable et un certificat reconnu par les
navigateurs, et une application sur iPhone et Android.

## Décision

1. **Estran pilote le Tailscale déjà installé, il ne l'embarque pas.** La commande
   `tailscale` de la machine (trouvée dans le `PATH` ou aux emplacements d'installation de
   Windows et macOS) est appelée sans shell : `status --json`, `login --json` (lien de
   connexion, aussi en QR code), `serve status --json`, `serve --bg --yes --https=443
   http://127.0.0.1:<port>` et `serve --yes --https=443 off`
   (`estran.modules.plateforme.tailscale`). Aucun compte n'est créé à la place de la
   personne ; aucune clé d'authentification n'est stockée.
2. **Dans le tailnet seulement, jamais sur Internet.** `funnel` n'est jamais appelé. La
   publication est refusée si Funnel est ouvert sur l'adresse, et toute requête portant
   l'en-tête `Tailscale-Funnel-Request` (posé par `tailscaled` sur ce qui vient d'Internet)
   est refusée par l'intergiciel, quel que soit le nom demandé.
3. **Ne retirer que ce qu'Estran a créé.** La publication est notée dans
   `<racine>/telephone.json` (nom, cible, port, date). Estran refuse de remplacer une
   publication du port 443 qui sert autre chose ; au retrait, il n'éteint la publication que
   si elle pointe encore vers sa cible, sinon il l'oublie et la laisse en place. Au lancement,
   si le port de l'interface a changé (port préféré occupé), la publication est remise à jour
   en arrière-plan, seulement si elle est encore la sienne.
4. **Le nom du tailnet n'est admis qu'une fois publié, et sous conditions.** L'intergiciel
   ajoute le nom noté dans `telephone.json` aux noms d'hôte acceptés. Toute requête arrivée
   par ce nom :
   - doit être en HTTPS (schéma vu par uvicorn d'après `X-Forwarded-Proto`, posé par
     `tailscale serve` et pris des seules adresses de confiance, 127.0.0.1) ; le cookie de
     session porte alors `Secure` (ADR 0080) ;
   - est refusée si l'authentification est coupée ou si aucun mot de passe n'existe : un
     appareil du tailnet ne peut jamais créer le premier mot de passe ni ouvrir l'assistant de
     premier lancement ;
   - n'atteint ni les routes de l'application de bureau (jeton local), ni les réglages de
     l'accès (`POST`/`DELETE /api/telephone/*`) ;
   - passe ensuite le contrôle ordinaire : session par mot de passe ou clé d'accès,
     limitation des essais (ADR 0038, 0050) ;
   - si `api.telephone_comptes` est rempli, doit venir d'un de ces comptes Tailscale
     (`Tailscale-User-Login`, posé par `tailscaled`, qui efface toute valeur fournie par le
     client).
   `ContexteApi.requete_locale` traite désormais comme distante toute requête arrivée du
   bouclage sous un autre nom que `localhost`/`127.0.0.1`/`[::1]` : c'est un mandataire local
   qui relaie un autre appareil.
5. **Les réglages ne se font que depuis la machine.** Les routes `POST /api/telephone/connexion`,
   `POST` et `DELETE /api/telephone/publication` exigent une requête locale (bouclage, ou
   tunnel SSH pour une machine sans écran) en plus de la session. La publication exige que
   l'authentification soit active et le mot de passe créé.
6. **Assistant en étapes.** Page « Accès depuis le téléphone » (Paramètres et technique,
   Utilisation) : installer Tailscale, connecter la machine (lien et QR code, relecture
   automatique toutes les 5 s), activer les certificats HTTPS (lien vers la console DNS),
   interface protégée, publier (adresse et QR code), puis installer l'application sur le
   téléphone. Même parcours en ligne de commande : `estran telephone
   etat|connecter|activer|retirer`, QR codes dans le terminal. QR codes générés côté cœur par
   `segno` (pur Python, BSD), en SVG à fond clair fixe pour rester lisible avec tous les
   thèmes.
7. **Application installable (PWA).** `manifest.webmanifest` (nom, couleurs du thème clair,
   icônes 192 et 512 px, icône masquable, `display: standalone`), icône Apple et un service
   worker minimal. Le service worker ne met **jamais** en cache une réponse de l'API ni une
   page de l'interface : seule une page « Estran est injoignable » (et son icône) est gardée,
   servie quand une navigation échoue. Ces fichiers sont servis à la racine sans session (ils
   ne contiennent rien de privé et le navigateur les demande sans cookie) ; le service
   worker n'est pas enregistré dans l'application de bureau (Tauri).

## Conséquences

- Le téléphone joint Estran par `https://<machine>.<tailnet>.ts.net/` partout où il a du
  réseau, sans port ouvert sur la box ni sur Internet ; les clés d'accès WebAuthn deviennent
  possibles depuis le téléphone (certificat reconnu, nom stable).
- Sécurité en couches : appartenance au tailnet, puis mot de passe ou clé d'accès d'Estran,
  puis, au choix, liste de comptes Tailscale. Une erreur de réglage de Funnel ne suffit pas à
  exposer Estran.
- Sous Linux, le compte qui fait tourner Estran doit être autorisé à piloter `tailscaled`
  (`sudo tailscale set --operator=$USER`) ; l'erreur l'explique. Sur un Pi en service système,
  le compte de service est concerné.
- La fonction `serve` de Tailscale doit être permise par le tailnet (HTTPS activé dans la
  console) ; si Tailscale demande une validation, son lien est montré dans le détail de
  l'erreur.
- Nouvelle dépendance : `segno`.
- À vérifier sur le matériel (pas faisable dans la CI) : publication réelle sous Windows,
  macOS et Linux, connexion par `login --json`, installation de l'application sur Android et
  iPhone, clé d'accès inscrite depuis le téléphone.
