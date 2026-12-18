# ADR 0096 : API à jeton pour les programmes clients

- Statut : proposée
- Date : 2026-12-18
- Demande : Guillaume, 18 décembre

## Contexte

Le propriétaire confie du travail à Estran depuis l'interface, Telegram, une tâche planifiée
ou une issue GitHub (ADR 0071). Un programme à lui (script, domotique, autre machine) ne peut
pas le faire : l'API locale est faite pour un navigateur (cookie de session, en-tête
`X-Estran`, noms d'hôte locaux).

## Décision

1. **Une demande d'un programme client devient une carte** du kanban de l'agent que vise son
   jeton, comme une carte créée dans l'interface. Rien d'autre ne change : routeur, budgets
   (`budgets.yaml`), politique et circuit d'approbation, outils et leur protection anti-SSRF,
   validation, reçus. Auteur `api:<nom du jeton>`, origine rappelée dans la description.
   L'agent est réveillé tout de suite.
2. **Le client suit et lit, il ne décide pas.** Il peut créer une carte, lister les siennes,
   lire l'état, le motif et le livrable, suivre les changements (SSE) et annuler sa carte.
   Il ne répond à aucune demande d'approbation ni question de l'agent, n'écrit pas dans une
   boucle en cours, ne voit aucune autre carte ni aucune autre route. Quand la carte attend le
   propriétaire, il voit seulement « l'agent attend une décision du propriétaire dans
   Estran ».
3. **Routes** sous `/api/client` : `GET /api/client`, `POST|GET /api/client/cartes`,
   `GET /api/client/cartes/{id}`, `…/flux`, `POST …/annuler`. Les états sont ceux du kanban
   (`a_faire`, `en_cours`, `en_attente_approbation`, `en_validation`, `termine`, `bloque`,
   `annule`) avec leur libellé.
4. **Jetons** (`<données>/jetons_api.json`, droits 600) créés et retirés dans
   *Configuration › Jetons d'API*. Un jeton = un programme, un agent, un projet. Il est montré
   une seule fois ; seule son empreinte SHA-256 est gardée (256 bits d'aléa : pas de sel
   utile), comparée en temps constant. Le fichier est relu à chaque requête : un jeton retiré
   est refusé à la requête suivante. Préfixe `estran_`, masqué dans les journaux (ET-SEC-02).
5. **Authentification** : sur `/api/client`, le jeton porteur (`Authorization: Bearer`) est
   la seule clé. Ni cookie, ni `X-Estran`, ni contrôle de l'hôte : un client distant passe par
   un mandataire TLS (Tailscale Serve, Caddy) qui garde son propre nom, et le contrôle de
   l'hôte protège les cookies contre le rebond DNS, pas un jeton qu'une page piégée ignore et
   ne peut pas ajouter sans pré-vérification CORS, que l'API ne satisfait jamais. L'écoute
   reste limitée à l'interface de bouclage (ET-SEC-06). Le jeton n'ouvre aucune autre route.
6. **Garde-fous** : une carte n'est visible que du jeton qui l'a créée ; au plus 5 cartes
   actives par jeton (`429` avec `Retry-After`), les budgets bornant la dépense ; en-tête
   `Idempotency-Key` facultatif (même clé et même demande dans les 24 h : la carte déjà créée
   est rendue ; demande différente : `409`). Correspondance carte, jeton et clé dans
   `<données>/taches_api.json` (2 000 dernières).

## Ce qui ne change pas

Estran reste un agent autonome qui travaille sur son kanban, sous les budgets et la
politique du propriétaire, qui seul tranche les approbations, les questions et les
validations. Le programme client est une porte d'entrée de plus vers le kanban, au même rang
que l'interface, Telegram ou une issue GitHub, avec moins de droits qu'elles.

## Alternatives écartées

- **Laisser le client répondre aux approbations ou envoyer des messages à la boucle** : un
  tiers déciderait à la place du propriétaire, ou son texte entrerait dans la boucle comme un
  message du propriétaire.
- **Tables dans `commun.db`** : demande une migration commune et un format d'export. Les
  jetons suivent le modèle d'`acces.json` ; la correspondance des cartes est bornée et
  reconstructible. À revoir si plusieurs processus servent l'API.

## Conséquences

- Un programme du propriétaire peut confier du travail à Estran et en récupérer le résultat ;
  chaque carte reste visible et pilotable dans le kanban.
- Depuis une autre machine, il faut un mandataire TLS ou un tunnel SSH vers l'API locale
  (ADR 0097).
- Un jeton fuité permet de créer des cartes sur un agent, dans ses budgets et sous sa
  politique, jusqu'à ce qu'il soit retiré ; il ne donne accès à rien d'autre.
