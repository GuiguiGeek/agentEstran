# ADR 0021 : canaux Telegram et e-mail, centre de contrôle du propriétaire

- Statut : proposée
- Date : 2026-12-08

## Contexte

Telegram est le canal principal (notifications, approbations par boutons, commandes) et
l'e-mail le secours (EF-HUM-06), avec les commandes minimales d'EF-HUM-07, les messages libres
lus au prochain appel de modèle (EF-HUM-08) et une liste blanche d'expéditeurs (EF-HUM-10,
ET-SEC-08). Tout doit rester gratuit. L'API Bot de Telegram refuse deux relèves simultanées
(`getUpdates`) avec le même jeton, alors que chaque agent est un processus.

## Décision

1. **Contrat `Canal` 0.2.0** : `nom`, `envoyer`, `demander_approbation(demande)` qui
   n'attend plus la réponse, `recevoir()` qui rend des `MessageEntrant` (commande, texte
   libre, ou réponse à une demande) des seuls expéditeurs autorisés.
2. **Telegram sans bibliothèque tierce** : l'API Bot est gratuite et se résume ici à quatre
   méthodes (`sendMessage`, `getUpdates`, `answerCallbackQuery`) ; `httpx`, déjà présent via
   LiteLLM et désormais déclaré, suffit. On évite ainsi aiogram ou python-telegram-bot et
   leurs dépendances (surface d'attaque, ADR 0003). Boutons Approuver, Refuser, Modifier en
   clavier en ligne (`ap:<demande>:<a|r|m>`, 64 octets au plus). Les erreurs ne reprennent
   jamais l'URL, qui contient le jeton.
3. **E-mail avec la bibliothèque standard** : SMTP (TLS direct ou STARTTLS), relève IMAP des
   non lus. Une commande n'est retenue que si l'expéditeur est autorisé et si l'en-tête
   `Authentication-Results` du serveur de réception valide DKIM ou SPF pour son domaine.
   Réponse à une demande : objet `[Estran] Approbation <id>`, message commençant par
   APPROUVER, REFUSER ou MODIFIER.
4. **Secours** : `CanalSecours` envoie par le premier canal qui répond (Telegram puis e-mail)
   et reçoit de tous. Un canal actif mais mal configuré est écarté avec un événement en
   erreur, sans empêcher l'agent de démarrer. Secrets : variable d'environnement au nom du
   secret en majuscules (`TELEGRAM_JETON`), en attendant le coffre (ET-SEC-01).
5. **Un seul lecteur, le superviseur** : son `CentreControle` écoute les canaux, enregistre
   les réponses, remet les cartes « En cours », fait expirer les demandes, débloque les cartes
   arrêtées par un budget de période, et exécute les commandes : `/statut`, `/kanban`,
   `/tache`, `/priorite`, `/approbations`, `/approuver`, `/refuser`, `/modifier`, `/budget`,
   `/pause`, `/reprise`, `/arret`, `/aide`. Tout autre texte va à l'agent (`@agent` pour en
   choisir un) par la liaison du superviseur. Les agents, eux, envoient directement
   (notifications et demandes), ce que l'API permet depuis plusieurs processus.
6. **Sans canal** : `estran controle commande "/approuver <id>"` exécute n'importe quelle
   commande depuis la ligne de commande ; l'interface de l'étape 1.8 pourra appeler le même
   centre.

## Conséquences

- Aucun coût : API Bot gratuite, e-mail par le compte du propriétaire.
- Pas de webhook : la relève longue fonctionne derrière un NAT (Raspberry Pi, PC), sans port
  ouvert ni certificat.
- Les réponses d'e-mail dépendent de l'en-tête posé par le fournisseur de la boîte d'Estran ;
  `exiger_authentification: false` existe pour un serveur qui n'en pose pas, à éviter.
- Alertes de monitoring (EF-ALR-03) et autres canaux en plugin pourront réutiliser le contrat.
