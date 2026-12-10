# ADR 0048 : approbations, bible, connaissances et système de composants dans l'interface

- Statut : proposée
- Date : 2026-12-10

## Contexte

La recette étendue à tous les lots (ADR 0046) laissait cinq exigences de l'interface sans
test : la bible n'était pas consultable depuis le tableau de bord (EF-QUA-03), aucune
approbation ne se donnait depuis l'interface (EF-GUI-04), seule l'annulation d'une carte
demandait confirmation (EF-GUI-05), le système de composants n'était vérifié par rien
(EF-GUI-06) et la configuration ne se modifie pas par formulaires (EF-GUI-03, traité dans
une pull request suivante avec WebAuthn). Le lot 5 avait aussi reporté le flux cumulé par
état du kanban, faute d'historique des transitions (ADR 0037).

## Décision

1. **Historique des états des cartes** : table `transition_carte` dans `agent.db`
   (migration agent 0006, `VERSION_SCHEMA_AGENT = 6`), une ligne par changement d'état, plus
   la naissance de la carte, écrite par `KanbanSQLite` dans la même transaction que le
   changement. La vue « Flux du kanban » en tire le nombre de cartes dans chaque état à la
   fin de chaque jour (aires empilées). Une carte née avant la migration compte dans son état
   actuel depuis sa création : l'historique ne s'invente pas.
2. **Approbations depuis l'interface** : `GET /api/approbations` et
   `POST /api/approbations/{id}` (`approuvee`, `refusee`, `modifiee` avec consigne
   obligatoire). Même effet que le bouton Telegram : réponse journalisée dans le registre
   chaîné de `commun.db` (canal « interface », auteur « proprietaire »), carte remise
   « En cours », agent réveillé si le superviseur est là. Une demande déjà tranchée ailleurs
   répond 409.
3. **Accueil = actions fréquentes** : l'écran « Agents » commence par les demandes en
   attente (approuver ou refuser en un clic), chaque fiche d'agent porte « Nouvelle tâche »
   (formulaire, puis « Créer » : deux clics) et « Suspendre » (un clic).
4. **Bible des projets** (`GET /api/bible`, page `#/bible`) : par agent, projet, nature,
   recherche plein texte (la même que l'outil de l'agent), entrées remplacées ou annulées sur
   demande, reçu de la carte d'origine. Lecture seule : annoter reste un geste de l'agent ou
   de la ligne de commande.
5. **Connaissances** (page `#/connaissances`) : souvenirs de la mémoire (suppression),
   sources de `sources.yaml` (retrait : déclaration et portions), compétences en service,
   partagées dans l'annuaire d'abord. `ContexteApi.dossier_config` désigne le dossier de
   configuration (par défaut celui d'`interface.yaml`).
6. **Confirmation nommée** : composant unique `BoutonSuppression` (fenêtre `alertdialog`)
   pour supprimer un agent, un souvenir ou une source ; le titre nomme la cible
   (« Supprimer l'agent « veille » ? »), le focus va sur « Garder », l'erreur s'affiche dans
   la fenêtre.
7. **Système de composants vérifié** : `tests/conformite/test_systeme_composants.py`
   contrôle sans navigateur que couleurs, polices et espacements de `styles.css` viennent des
   jetons `--estran-*`, que chaque thème livré définit tous les jetons utilisés sans repli,
   qu'aucun composant ne fixe en ligne couleur, police ou marge, que les dessins lisent leurs
   couleurs dans le thème, et que boutons et champs viennent d'un seul jeu de classes. Les
   tests axe-core couvrent déjà chaque page dans chaque thème.

## Conséquences

- Les pages Bible et Connaissances entrent dans la navigation et dans les tests axe-core de
  tous les thèmes.
- `transition_carte` grandit d'environ cinq lignes par carte : négligeable devant les tours
  et les spans. Elle part dans les exports comme toute table d'`agent.db`.
- Une suppression d'agent depuis l'interface exige toujours une suspension préalable
  (ADR 0036) ; l'interface affiche le refus dans la fenêtre.
- Reste pour la pull request suivante : formulaires de configuration (EF-GUI-03) et clés
  d'accès WebAuthn.
