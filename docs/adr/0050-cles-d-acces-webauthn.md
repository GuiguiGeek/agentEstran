# ADR 0050 : clés d'accès WebAuthn

- Statut : proposée
- Date : 2026-12-10

## Contexte

ET-SEC-07 recommande les clés d'accès (passkeys WebAuthn) en plus du mot de passe Argon2id.
L'ADR 0038 les avait reportées : elles demandent un contexte sécurisé et une bibliothèque de
plus. Ajouter une dépendance n'est pas retenu ici ; `cryptography`, déjà présente pour le
coffre, fait les vérifications de signature.

## Décision

1. **Serveur WebAuthn minimal, maison** (`api/webauthn.py`) : défis aléatoires de 32 octets
   à usage unique (5 minutes), contrôle de `clientDataJSON` (type, défi, origine, pas de
   cadre d'une autre origine), de `authenticatorData` (empreinte du site, présence de
   l'utilisateur), signature de `authenticatorData ‖ SHA-256(clientDataJSON)` par la clé
   publique inscrite, compteur de signatures croissant dès que l'authentificateur en tient
   un. Algorithmes ES256, EdDSA et RS256 (2048 bits au moins). Décodeur CBOR borné (taille,
   profondeur) limité aux types employés par WebAuthn.
2. **Attestation « none »** : un seul compte, déjà connecté pour inscrire une clé ; le
   modèle de l'authentificateur n'est pas contrôlé.
3. **Stockage** : `acces.json` (droits 600) garde, par clé, l'identifiant, la clé publique
   COSE, le compteur, le site, le nom donné et les dates ; jamais de secret. Vingt clés au
   plus. Changer le mot de passe (interface ou terminal) garde les clés ; on les retire une
   à une, avec confirmation.
4. **Site** : l'identifiant de site est le nom d'hôte de l'origine. Les navigateurs
   refusent les adresses IP : l'interface, ouverte à `127.0.0.1`, renvoie vers
   `http://localhost:<port>/`. Hors de `localhost`, HTTPS est exigé.
5. **Routes** : `POST /api/session/cles/options` et `POST /api/session/cles` (session
   requise), `GET /api/session/cles`, `DELETE /api/session/cles/{id}`, puis
   `POST /api/session/cle/options` et `POST /api/session/cle` pour se connecter. Une
   connexion par clé respecte le blocage après échecs du mot de passe.

## Conséquences

- Tests : authentificateur logiciel (trois algorithmes, rejeu, origine, site, compteur) et
  authentificateur virtuel de Chromium de bout en bout.
- Les vraies clés (clé de sécurité USB ou NFC, empreinte, téléphone) restent à essayer sur
  le matériel du propriétaire.
- Correction au passage : une connexion juste après un changement de mot de passe fait dans
  le terminal n'est plus fermée à la requête suivante.
