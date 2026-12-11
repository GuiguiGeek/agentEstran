# ADR 0060 : détail d'une carte, tout ce qu'elle a produit

- Statut : proposée
- Date : 2026-12-11

## Contexte

Guillaume veut que tout soit consultable dans l'interface graphique, à commencer par ce que
produit une carte. L'ADR 0057 a rendu visible le résultat livré et l'historique des tours.
Restaient hors de l'interface : les fichiers écrits par l'agent, les notifications qu'il a
envoyées, les demandes d'approbation de la carte (visibles seulement dans Alertes, sans lien
avec la carte), l'historique des validations au fil des tentatives (seul le dernier motif
était sur la carte), les délégations et les sous-agents (présents dans le reçu, sans
affichage).

## Décision

1. **Route `GET /api/agents/{agent}/cartes/{id}/detail`** : la carte, ses boucles (reçu et
   tours, comme `…/recus`), toutes ses actions (outil, statut, paramètres masqués, début du
   résultat), les fichiers qu'elle a écrits ou supprimés (dernière opération faite par
   chemin, d'après `ecrire_fichier` et `supprimer_fichier`), ses notifications
   (`notifier_proprietaire`) et ses demandes d'approbation (`commun.db`).
2. **Route `GET …/fichier?chemin=`** : contenu d'un fichier produit, servi seulement si une
   action faite de la carte l'a écrit (404 sinon, 410 s'il a été supprimé), résolu comme
   l'outil l'a fait (dossier de travail du projet ou dossier autorisé d'`outils.yaml`, donc
   jamais hors des racines autorisées), tronqué à 512 Kio, binaire signalé sans contenu.
3. **Interface** : le bouton « Détail » remplace « Reçu » sur les cartes (Kanban, Bible). Il
   est présent dès qu'une boucle a pu traiter la carte, annulée comprise. Une fenêtre large
   à onglets (`composants/DetailCarte.tsx`) montre : Résultat, Tentatives et validations
   (verdict, motif, niveau, modèles, coût, décisions, sources et historique des tours de
   chaque tentative), Fichiers (contenu affichable), Notifications, Approbations (raison,
   paramètres, réponse), Délégations (délégations, sous-agents et leurs résultats).

## Conséquences

- Plus rien de ce qu'une carte produit n'est réservé aux fichiers ou à la base.
- Les fichiers produits hors des outils de fichiers (commande exécutée dans le bac à sable)
  ne sont pas listés : seule une écriture journalisée est sûre à servir.
- La fenêtre suit les conventions du fil sur l'ergonomie ; elle pourra devenir un panneau
  latéral quand la navigation sera refondue.
