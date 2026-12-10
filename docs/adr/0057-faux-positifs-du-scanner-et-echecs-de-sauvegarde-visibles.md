# ADR 0057 : faux positifs du scanner de secrets et échecs de sauvegarde visibles

- Statut : proposée
- Date : 2026-12-10

## Contexte

Lors d'un essai réel sous Windows (modèle local llama.cpp, agent `yann`), la carte « test 02 »
s'est terminée correctement, mais le point de sauvegarde de fin de carte a échoué :
« Export bloqué : 8 secret(s) probable(s) », dans `agents/yann/boucles/2026-12/tour.jsonl`
et dans plusieurs objets `archive/sha256/…` (messages des tours, points de reprise), avec
seulement deux empreintes répétées.

Cause : llama.cpp tire chaque identifiant d'appel d'outil au hasard, 32 caractères parmi
62 (minuscules, majuscules, chiffres), sans préfixe. Ces identifiants sont recopiés dans la
colonne `appels_outils` du tour, dans les messages `assistant` (`id`) et `tool` (`id_appel`)
et dans chaque point de reprise. Leur entropie dépasse le seuil de 4,5 bits par caractère
deux fois sur trois (mesuré sur 10 000 tirages ; 99 % avec le préfixe `chatcmpl-` des
identifiants de réponse) : un point sur trois environ passait, d'où un échec qui semblait
aléatoire. Le même genre de faux positif avait été corrigé pour les clés d'idempotence (lot 7).

Le blocage lui-même n'était visible que dans le journal (événement `sauvegarde.automatique`
en erreur) : aucun point ne se créait plus, sans alerte ni trace dans la page « Sauvegardes ».

## Décision

1. **Contexte des identifiants.** La règle d'entropie ne s'applique pas à la valeur d'un
   champ d'identifiant connu (`id`, `call_id`, `tool_call_id`, `tool_use_id`, `id_appel`,
   `response_id`, `request_id`, `system_fingerprint`, `signature`, `thought_signature`,
   `encrypted_content`, `cle_idempotence`…), que le champ soit en JSON, en JSON échappé, en
   YAML ou en `cle=valeur`, ni à un jeton qui porte un préfixe d'identifiant de fournisseur
   (`chatcmpl-`, `call_`, `toolu_`, `msg_`, `resp_`…). Les motifs de clés connues, les mots
   de passe et les identifiants dans une URL restent vérifiés partout, y compris dans ces
   champs : `{"id": "sk-ant-…"}` reste bloqué. Un jeton aléatoire dans un autre champ
   (`api_key`, `description`…) aussi.
2. **Échec noté.** `PointsSauvegarde.creer` écrit le dernier échec dans
   `<données>/sauvegardes/dernier_echec.json` (date, nom, déclencheur, agent, carte, première
   ligne de l'erreur, détections : chemin, ligne, règle, empreinte ; jamais la valeur) et
   l'efface au premier point réussi. Un « point déjà en cours » n'est pas un échec.
3. **Alerte.** Nouvelle règle `sauvegarde` d'`alertes.yaml` (avertissement, rappel toutes les
   12 h dans le fichier livré) : la sonde du superviseur lit ce fichier ; l'alerte reste
   ouverte tant qu'aucun point n'a réussi, part par Telegram ou e-mail comme les autres, et se
   résout seule ensuite.
4. **Page « Sauvegardes ».** `GET /api/sauvegardes` rend `echec` ; la section « Dernier point
   non créé » l'affiche avec le tableau des détections. Deux boutons : « Faux positifs :
   autoriser N empreintes et réessayer » (`POST /api/sauvegardes/autoriser`, qui n'accepte que
   des empreintes SHA-256 et les ajoute à `.secrets-autorises` avec un commentaire daté) et
   « Réessayer sans rien autoriser ».

## Conséquences

- Les points de fin de carte passent avec llama.cpp, et avec les identifiants des autres
  fournisseurs, sans rien autoriser à la main.
- Un vrai secret rangé dans un champ nommé comme un identifiant et qui ne suit aucun motif de
  clé connu passerait la règle d'entropie. Le risque est jugé faible : ces champs sont remplis
  par les fournisseurs ou par Estran, pas par l'utilisateur.
- L'autorisation depuis l'interface repose sur le jugement du propriétaire, qui voit le
  fichier et la ligne mais pas la valeur : la page lui dit comment trancher.
- Le point reste refusé en entier tant qu'un secret probable demeure (pas d'export partiel :
  une restauration doit rendre un état cohérent), mais le refus ne passe plus inaperçu.
