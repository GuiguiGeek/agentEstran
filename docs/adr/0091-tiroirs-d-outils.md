# ADR 0091 : tiroirs d'outils ouverts à la demande

- Statut : proposée
- Date : 2026-12-16
- Demande : Guillaume, 16 décembre (issue #134)

## Contexte

Les compétences se chargent déjà à la demande (ADR 0030), mais tous les schémas d'outils
permis (outils intégrés, coordination, Git, web, serveurs MCP) partaient à chaque tour. Au-delà
de quelques dizaines d'outils, la facture de tokens grossit et les petits modèles locaux
choisissent moins bien.

## Décision

1. **Tiroirs.** Chaque outil a un tiroir (`core/tiroirs.py`) : clé `tiroir` de sa fiche si
   elle existe, `mcp:<serveur>` pour un outil MCP, sinon une table des outils intégrés
   (`web`, `git`, `rag`, `coordination`). Tout le reste, et tout outil de plugin sans clé, est
   dans le **noyau** : fichiers, exécution, `rappel`, `plan`, `competence`,
   `notifier_proprietaire`.
2. **Présentation.** Le modèle reçoit le noyau, les tiroirs ouverts, et `ouvrir_tiroir(nom)`
   tant qu'un tiroir reste fermé. Sa description liste les tiroirs fermés et leurs outils ; le
   paramètre `nom` est une énumération de ces tiroirs.
3. **Ouverture.** `ouvrir_tiroir` est traité par la boucle elle-même (comme une lecture, sans
   journal d'action ni politique) : il n'exécute rien et n'ajoute que le nom du tiroir à
   `_Etat.tiroirs`, gardé dans le point de reprise. Il vaut pour le reste de la boucle ; une
   nouvelle boucle repart du noyau.
4. **Droits, deux fois.** Un tiroir ne contient que les outils que `politique.yaml` permet à
   l'agent et au projet ; un tiroir sans outil permis n'est ni proposé ni ouvrable. À
   l'exécution, la politique juge chaque appel comme avant.
5. **Appel d'un tiroir fermé.** Un modèle qui appelle directement un outil d'un tiroir fermé
   n'est pas refusé : la politique juge l'appel, et le tiroir s'ouvre pour la suite. Un refus
   coûterait un tour sans rien protéger de plus.
6. **Mode plat** : `boucle.outils_par_tiroirs: false` présente tous les outils permis à chaque
   tour, comme avant. Défaut : tiroirs.

## Conséquences

- Contexte plus court par défaut ; un tiroir ouvert change la liste d'outils, donc le préfixe
  mis en cache par le fournisseur, une fois par ouverture.
- L'ouverture d'un tiroir émet l'événement `boucle.tiroir` (page « Débogage ») mais n'apparaît
  pas dans le journal des actions de la carte.
- Pas de changement de contrat ni de schéma de base ; `ConfigBoucle` gagne un champ.
