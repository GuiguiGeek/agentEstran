# ADR 0036 : créer, cloner, suspendre et supprimer des agents

- Statut : proposée
- Date : 2026-12-09

## Contexte

Le propriétaire DOIT pouvoir créer, cloner, suspendre et supprimer un agent depuis le
tableau de bord ou la configuration (EF-AGT-05), sans que l'arrêt d'un agent touche les
autres (EF-AGT-03). Jusqu'ici, un agent existait quand son dossier `agents/<nom>/` existait
(`estran donnees initialiser --agent`), le superviseur lisait cette liste une fois au
démarrage, et la suspension n'était qu'une commande passagère au processus vivant.

## Décision

1. **Un agent existe par son dossier de données** ; son profil vit soit dans
   `config/agents.yaml` (écrit à la main, avec ses commentaires), soit dans
   `config/agents.d/<nom>.yaml` (un fichier par agent, écrit par la ligne de commande ou le
   tableau de bord). `charger_agents` fusionne les deux ; un même agent décrit aux deux
   endroits est une erreur de configuration. On évite ainsi de réécrire `agents.yaml` et
   d'en perdre les commentaires (PyYAML ne les garde pas). `agents.d/` est relu à chaud
   comme le reste.
2. **Créer** : nom vérifié, profil validé avec les salons de la configuration avant toute
   écriture, puis profil écrit (le profil par défaut si aucun n'est donné et que
   `agents.yaml` n'en a pas) et bases de l'agent créées et migrées.
3. **Cloner** : nouveau profil copié de la source (sans la suspension) ; sur demande
   (`--avec-rag`), l'index RAG est copié par l'API de sauvegarde de SQLite, cohérente même
   si la source tourne. Le kanban, le journal, la mémoire et la bible ne sont pas copiés :
   un clone ne doit pas reprendre les cartes ni les souvenirs d'un autre.
4. **Suspendre** durablement : un marqueur `agents/<nom>/suspendu.json` (motif, date), qui
   voyage avec les données et le dépôt d'état ; ou `suspendu: true` dans le profil, pour
   suspendre par la configuration. **Reprendre** retire le marqueur ; une suspension écrite
   dans le profil se retire dans le profil.
5. **Supprimer** ne détruit rien : l'agent doit être suspendu et arrêté, puis son dossier et
   son profil d'`agents.d` partent dans `<racine>/corbeille/agents/<nom>-<date>/`. On peut
   le restaurer en remettant le dossier en place.
6. **Le superviseur suit la liste à chaud** (`Superviseur(agents_voulus=…)`) : à chaque
   vérification de la configuration (2 s par défaut), il lance les agents voulus qui ne
   tournent pas et arrête proprement, un par un, ceux qui sont suspendus ou supprimés (arrêt
   par agent, les autres continuent). L'état publié montre les agents suspendus avec leur
   motif. L'annuaire, le centre de contrôle et le planificateur suivent la même liste.
7. **Ligne de commande** : `estran agents creer | cloner | suspendre | reprendre | supprimer`.
   **API locale** (superviseur requis, mêmes protections que les autres écritures) :
   `POST /api/agents`, `POST /api/agents/{agent}/cloner`,
   `PUT /api/agents/{agent}/suspension`, `DELETE /api/agents/{agent}`. Les écrans du
   tableau de bord viendront avec le lot 5 (monitoring) ; l'API est prête.

## Conséquences

- Plus besoin de redémarrer le superviseur pour ajouter ou retirer un agent.
- La suspension par commande (`/api/agents/{agent}/commandes`) reste : elle met en pause un
  agent vivant, sans survivre à un redémarrage ; la suspension de cet ADR arrête le
  processus et dure jusqu'à la reprise.
- Les règles d'approbation et les budgets propres à un agent (`politique.yaml`,
  `budgets.yaml`) ne sont pas copiés par le clonage : un clone hérite des règles générales,
  au propriétaire de lui en donner de propres.
- Un agent créé par la configuration seule (profil ajouté à la main) n'a pas encore de
  données : `estran agents creer <nom>` les crée en gardant ce profil.
