# ADR 0035 : alertes du superviseur

- Statut : proposée
- Date : 2026-12-09

## Contexte

EF-ALR-01 demande des règles par défaut (budget à 80 % et 100 %, taux d'erreur anormal,
boucle sans progrès, module muet, disque presque plein, fournisseur de modèle indisponible,
approbation en attente), EF-ALR-02 des règles paramétrables (seuils, canaux, plages de
silence), EF-ALR-03 l'envoi sur Telegram avec l'e-mail en secours et l'affichage dans le
tableau de bord. Le superviseur reçoit déjà les événements de tous les agents sur son bus ;
le centre de contrôle (ADR 0021) tient les canaux ; le gardien des budgets envoie déjà, depuis
chaque agent, une alerte à 80 % et à 100 % d'un plafond (ADR 0019).

## Décision

1. **Moteur `estran.core.alertes.MoteurAlertes` dans le superviseur**, puits de son bus
   (`recevoir` ne fait que garder les événements utiles, jamais de blocage) et tâche
   périodique (`periode_s`, 30 s). Les événements utiles aux règles (`budget.alerte`,
   `boucle.coupe_circuit`, `modeles.generer`, `modeles.appel`) sont transmis par les agents
   même télémétrie coupée.
2. **Deux sortes de règles.** À état, réévaluées à chaque passage et résolues seules quand la
   condition disparaît : `erreurs` (part de spans en erreur d'un agent sur une fenêtre, lue
   dans les agrégats par minute, avec un minimum de spans), `module_muet` (agent sans
   battement depuis `delai_s` malgré les relances : le superviseur relance déjà un agent
   silencieux en 8 s, l'alerte dit que cela ne suffit pas), `disque` (seuil et seuil
   critique), `fournisseur` (échecs d'affilée d'un fournisseur, résolue au premier succès),
   `approbation` (demande ouverte depuis `delai_minutes`). Ponctuelles, nées d'un événement et
   résolues par l'acquittement : `budget`, `sans_progres`.
3. **Registre `RegistreAlertes` 0.1.0** (contrat), table `alerte` de `commun.db` (migration
   commune `0007`) : une seule alerte non résolue par `(regle, cle)`, rafraîchie à chaque
   constat (`vue_le`, `occurrences`) ; `notifiee_le`, `acquittee_le`, `resolue_le`. L'API
   lit ce registre même sans superviseur ; l'acquittement passe par le moteur.
4. **Configuration `config/alertes.yaml`**, relue quand le fichier change (comme
   `planification.yaml`, lue par le seul superviseur), schéma publié, commande
   `estran alertes verifier | lister | schema`. Par règle : `actif`, `gravite`, `canaux`
   (`null` : tous les canaux actifs dans l'ordre ; `[]` : interface seulement ; liste de noms,
   un nom désignant aussi un canal combiné qui le contient), `rappel_minutes`, et ses seuils.
   Plages de silence globales (`debut`, `fin`, `jours`, fuseau nommé ou celui de la machine),
   les alertes critiques passant par défaut.
5. **Envoi par `CentreControle.alerter`** : premier canal qui prend le message, dans l'ordre
   demandé (Telegram puis l'e-mail de secours par défaut). Une alerte tue par une plage de
   silence part à la fin de celle-ci si elle est toujours ouverte ; une alerte acquittée
   n'est plus rappelée. Les alertes de budget sont affichées sans être renvoyées par défaut
   (`canaux: []`), le gardien de l'agent les ayant déjà envoyées.

## Conséquences

- Les alertes apparaissent dans la page « Alertes », dans l'en-tête (nombre d'alertes
  ouvertes) et sur le tableau de bord, en direct par le flux SSE.
- Le moteur ne lit que ce que le superviseur sait déjà : pas de nouvelle sonde externe, rien
  de payant. Une sonde en panne est signalée (`alertes.sonde`) sans arrêter les autres.
- À faire plus tard si le besoin apparaît : règles par agent ou par projet, alertes
  personnalisées sur une métrique quelconque, envoi groupé (« digest ») après un silence.
