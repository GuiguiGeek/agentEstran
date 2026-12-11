---
nom: travailler-sur-un-depot
description: Modifier le code d'un dépôt git déclaré et livrer une demande de fusion (outils git_*), par exemple pour une tâche reçue par une issue GitHub.
---
# Travailler sur un dépôt

## Étapes
1. Relis la carte : ce qui est demandé, les fichiers cités, les critères. Reformule-les en
   deux phrases.
2. `git_preparer` (le dépôt de la carte). Note la branche `estran/…` et le dossier
   `depots/<nom>`.
3. Repère avant d'écrire : `lister_dossier`, `chercher_fichiers`, puis `lire_fichier` sur
   chaque fichier à modifier et sur ses tests.
4. Écris un plan numéroté de petites modifications. Une grosse demande se découpe en
   sous-cartes (`creer_carte`).
5. Pour chaque modification : `ecrire_fichier`, puis relis le fichier écrit.
6. Vérifie avec `executer_commande` depuis `/travail/depots/<nom>` : les tests concernés
   (par exemple `python -m pytest -q tests/…`), le linter s'il y en a un. En cas d'échec,
   lis l'erreur, corrige, recommence.
7. `git_etat` : seuls les fichiers voulus doivent apparaître. Retire ce qui est en trop.
8. `git_enregistrer` avec un message clair : une ligne de résumé, puis le détail.
9. `git_publier` : titre court ; description avec ce qui change, pourquoi, comment c'est
   vérifié, et « Closes #N » si la carte vient de l'issue N.
10. Réponse finale : le lien de la demande de fusion, la liste des fichiers modifiés et le
    résultat des vérifications.

## Règles
- Ne modifie que ce que la carte demande ; pas de reformatage ni de nettoyage annexe.
- N'invente pas un nom de fichier, de fonction ou d'option : cherche-le dans le dépôt.
- N'écris jamais de clé, de mot de passe ou de jeton dans un fichier.
- Si une vérification ne peut pas tourner (réseau coupé, dépendance absente), dis-le dans
  la description de la demande de fusion au lieu de prétendre qu'elle passe.
- Un refus de `git_publier` (« la branche a changé ») se règle par `git_preparer`, puis on
  republie.

## Exemples
Carte « #12 Corriger la faute dans le README » : `git_preparer` → `lire_fichier
depots/estran/README.md` → `ecrire_fichier` → relecture → `git_etat` (un seul fichier) →
`git_enregistrer` « Corrige une faute dans le README » → `git_publier` avec « Closes #12 »
→ réponse finale avec le lien.
