# ADR 0094 : sous-agents sur arbres git éphémères et intégration contrôlée

- Statut : proposée
- Date : 2026-12-16
- Issue : #135

## Contexte

Les sous-agents éphémères (ADR 0029) agissent sous le nom de leur parent et partagent ses
dossiers de travail. Sur un dépôt déclaré (ADR 0070), deux sous-agents lancés en parallèle
modifiaient donc le même arbre `depots/<nom>` : changements mêlés, commits croisés, et un
sous-agent pouvait publier lui-même une branche. Rien n'obligeait non plus le parent à
relire le travail et à passer les tests avant de l'intégrer sur sa branche `estran/<carte>`.

## Décision

1. **Un arbre par sous-agent et par dépôt.** Dans le processus d'un sous-agent
   (`RessourcesOutils.sous_agent`), les outils git ouvrent un `git worktree` éphémère
   `depots/<nom>--<mission>` sur la branche `estran/sa-<mission>`, créée depuis le dernier
   commit de la branche du parent. Le dépôt doit avoir été préparé par le parent
   (`git_preparer`) : le sous-agent ne va pas sur le réseau. Le worktree est verrouillé
   (`--lock`) pendant la mission.
2. **`.git` toujours hors du bac à sable.** Le fichier `.git` que git dépose dans l'arbre est
   retiré ; les métadonnées du worktree restent dans `<dépôt>.git/worktrees/` chez le parent,
   et git est toujours lancé avec `--git-dir` explicite, sans configuration ni crochets
   (mêmes garde-fous que l'ADR 0070).
3. **Jamais de publication par un sous-agent.** `git_publier` et le nouvel outil
   `git_integrer` sont dans `OUTILS_EXCLUS` et refusent de toute façon dans un sous-agent.
4. **Clôture en fin d'épisode.** L'épisode porte un champ `git` : par dépôt, branche
   éphémère, commit de départ, commits, fichiers modifiés et indicateur de travail non
   enregistré (perdu). L'arbre et ses métadonnées sont supprimés ; la branche n'est gardée
   que si elle porte des commits. Si le processus est arrêté de force (délai), le lanceur
   du parent efface les arbres de la mission (`nettoyer_arbres_mission`) ; la branche reste.
5. **Intégration contrôlée par le parent.**
   - `git_etat` avec `branche=estran/sa-…` montre les commits et le diff par rapport à la
     branche du parent, et note la branche (à ce commit) comme relue ;
   - `git_integrer` refuse une branche non relue (ou modifiée depuis la relecture), un arbre
     non enregistré ou une branche courante qui n'est pas `estran/…` ; il fusionne
     (`--no-ff`), puis lance la commande `tests` dans le bac à sable depuis le dossier du
     dépôt. Conflit : fusion abandonnée, rien ne change. Tests en échec : retour au commit
     d'avant, la branche du sous-agent reste disponible. Succès : la branche éphémère est
     supprimée. Rien n'est poussé : la publication reste `git_publier`, puis la revue du
     propriétaire.
   - Catégories `ecriture` et `execution` ; en mode restreint (sans isolation), approbation
     requise comme pour `executer_commande`.

## Conséquences

- Plusieurs sous-agents peuvent travailler en même temps sur le même dépôt, chacun dans son
  arbre, sans collision ; le parent reste le seul à intégrer et à publier.
- Le travail non enregistré d'un sous-agent est perdu à la fin de la mission : les consignes
  de `git_preparer` en mode sous-agent le rappellent.
- Le sous-agent part du dernier **commit** du parent : un travail non enregistré du parent
  n'y est pas.
- Le suivi des relectures est en mémoire du processus de l'agent : après un redémarrage, il
  faut relire la branche avant de l'intégrer.
- Avec les tiroirs d'outils (ADR 0091), `git_integrer` rejoint le tiroir « git ».
