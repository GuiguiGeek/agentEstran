# ADR 0038 : authentification de l'interface

- Statut : proposée
- Date : 2026-12-09

## Contexte

EF-TDB-07 exige que l'accès à l'interface soit protégé ; ET-SEC-07 précise : mot de passe
fort haché en Argon2id, clé d'accès WebAuthn recommandée, sessions expirantes, protection
contre la force brute. L'API n'écoute que sur l'interface de bouclage (ET-SEC-06) et refuse
déjà les requêtes intersites ; un seul propriétaire l'utilise.

## Décision

1. **Un compte, un mot de passe** d'au moins 12 caractères (5 caractères distincts au
   moins), haché en Argon2id (`argon2-cffi`, profil RFC 9106 « faible mémoire », 64 Mio,
   tenable sur un Raspberry Pi) dans `<racine>/acces.json`, droits 600, écrit de façon
   atomique.
2. **Premier lancement** : tant qu'aucun mot de passe n'existe, l'interface propose de le
   créer (une seule fois ; ensuite la route refuse). Le terminal peut le créer ou le changer :
   `estran interface --mot-de-passe`. Un changement, ici ou dans le terminal (détecté au
   changement du fichier), ferme toutes les sessions.
3. **Sessions** : jeton aléatoire de 256 bits dans un cookie `estran_session` `HttpOnly`,
   `SameSite=Strict`, gardé en mémoire du processus (un redémarrage déconnecte) ; fermée
   après `api.session_inactivite_min` (120) sans requête et au plus tard après
   `api.session_max_h` (12). Pas de `Secure` : l'interface est servie en HTTP sur la boucle
   locale ; une écoute réseau exigera HTTPS et ce drapeau.
4. **Force brute** : après 5 échecs consécutifs, chaque essai attend un délai qui double
   (1 s, 2 s, 4 s… jusqu'à 15 min) ; réponse 429 avec `Retry-After`.
5. **Tout `/api/` exige la session** sauf `/api/session` (état, connexion, déconnexion),
   `/api/session/configurer` et `/api/theme.css` (l'écran de connexion garde le thème
   choisi) ; les fichiers de l'application restent servis, sans données. L'interface monte
   un portail qui vérifie la session, affiche la création ou la connexion, et y revient à
   toute réponse 401.
6. **Activée par défaut** (`api.authentification: true`). `false` la coupe (poste à un seul
   utilisateur) ; les tests et la démonstration l'activent explicitement.
7. **WebAuthn reporté** : il demande une bibliothèque de plus et un contexte sécurisé, et
   n'apporte guère sur une interface locale à un seul compte ; à reprendre avec l'écoute
   réseau en HTTPS.

## Conséquences

- Le premier qui ouvre l'interface choisit le mot de passe : sur une machine partagée, le
  créer d'abord au terminal.
- Un mot de passe oublié se remplace au terminal, qui suppose l'accès au compte système.
- Les clients scriptés de l'API doivent d'abord ouvrir une session (`POST /api/session`).
