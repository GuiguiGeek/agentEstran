# ADR 0070 : outils git et demandes de fusion sur un dépôt déclaré

- Statut : proposée
- Date : 2026-12-11

## Contexte

Guillaume veut qu'Estran puisse travailler sur un dépôt GitHub, y compris sur son propre
code, et que Claude puisse lui déléguer des tâches (la délégation fera l'objet de
l'ADR 0071). Jusqu'ici, un agent pouvait seulement lancer `git` par `executer_commande`
dans le bac à sable : l'image du bac n'a pas git, le réseau y est coupé par défaut, aucun
jeton n'y est donné et rien n'empêchait de pousser sur `main`. Une suite de commandes shell
est aussi difficile à enchaîner pour un petit modèle local.

Contraintes : tout gratuit, secrets dans le coffre (ET-SEC-03), le code exécuté dans le
bac ne doit pas pouvoir sortir du bac (ET-SBX), et c'est le propriétaire qui fusionne.

## Décision

1. **Dépôts déclarés** dans `outils.yaml`, section `depots` : nom court, adresse HTTPS sans
   identifiants, secret du coffre (jeton limité à ce dépôt ; sur GitHub, « fine-grained
   token » avec Contents et Pull requests en écriture), branche de base, projets autorisés,
   auteur des commits, demandes en brouillon ou non. Aucun dépôt par défaut : sans dépôt
   déclaré (ou sans git sur la machine), les outils ne sont pas inscrits au catalogue et ne
   coûtent rien au contexte.
2. **Quatre outils simples** plutôt qu'une commande générique :
   - `git_preparer` (réseau, écriture) récupère la branche de base et ouvre ou reprend une
     branche `estran/<carte>` (ou `estran/<nom donné>`) ;
   - `git_etat` (lecture) : fichiers modifiés, commits depuis la base, détail d'un fichier ;
   - `git_enregistrer` (écriture) : `add -A` puis commit ;
   - `git_publier` (envoi externe, publication) : push sans forcer, puis demande de fusion
     par l'API GitHub, ou rappel de celle qui est déjà ouverte.
   Les modifications se font avec les outils de fichiers ; les tests avec
   `executer_commande` dans le bac (`/travail/depots/<nom>`).
3. **`.git` hors du bac.** L'arbre de travail est dans le dossier de travail du projet, le
   dossier git dans `agents/<agent>/git/<projet>/<nom>.git`, jamais monté dans le bac. git
   tourne sur la machine hôte, mais du code exécuté dans le bac ne peut ni poser un crochet
   ni modifier la configuration que git lirait ensuite. En plus : pas de configuration
   système ni personnelle, `core.hooksPath` vers un dossier vide, pas de `fsmonitor`, pas de
   liens symboliques, pas de sous-modules, HTTPS seul (`protocol.allow=never`).
4. **Jeton** lu dans le coffre à chaque appel et passé à git par l'environnement
   (`GIT_CONFIG_COUNT`, en-tête limité à l'adresse du dépôt) : il n'est ni dans la ligne de
   commande ni dans `.git/config`. Un dépôt public sans secret se clone, mais ne se publie
   pas.
5. **Branches** : on ne commit et ne pousse que sur `estran/…`, jamais en forçant. Un refus
   « non fast-forward » demande de relancer `git_preparer`. La branche de base ne change que
   par la fusion, faite par le propriétaire.
6. **Clés** : un commit dont les lignes ajoutées contiennent une clé reconnue (motifs du
   filtre de masquage, ET-SEC-02) est refusé et l'index est remis à zéro.
7. **Politique** : catégories standard. Avec la politique livrée, préparer (réseau) et
   publier (envoi externe, publication) demandent l'accord du propriétaire ; on peut
   autoriser `git_preparer` pour un agent ou un projet dans `politique.yaml`.
8. Les sous-agents n'ont pas `git_publier` (aucun lecteur de secret ne leur est donné).

## Conséquences

- Un agent peut faire une modification de bout en bout et livrer un lien de demande de
  fusion, visible dans le résultat de la carte.
- git doit être installé sur la machine (Git for Windows sous Windows) ; sans lui, les
  outils n'apparaissent pas.
- Pour lancer les tests dans le bac, il faut ajouter au réseau du projet les domaines
  d'installation (pypi.org, files.pythonhosted.org…).
- La demande de fusion automatique n'existe que pour github.com ; ailleurs, la branche est
  poussée et la demande s'ouvre à la main.
- Travail de fond sur le code d'Estran lui-même : un modèle local tient des retouches
  ciblées ; au-delà, le routeur escalade vers un modèle distant, dans la limite des budgets.
