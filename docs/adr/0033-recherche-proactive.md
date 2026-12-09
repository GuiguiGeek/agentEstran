# ADR 0033 : recherche proactive en lecture seule

- Statut : proposée
- Date : 2026-12-09

## Contexte

L'étape 4.7 couvre la section PRO des spécifications fonctionnelles : quand aucune carte n'est
éligible, l'agent peut lancer une recherche proactive sur des thèmes paramétrés par projet
(EF-PRO-01), en lecture seule, sans aucune action à effet externe (EF-PRO-02), dans un budget
quotidien dédié, en s'arrêtant dès qu'une carte devient éligible (EF-PRO-03) ; chaque session
produit un rapport sous forme de carte « Terminé » avec des propositions de cartes à valider
(EF-PRO-04) ; le mode est désactivable par agent et par projet (EF-PRO-05). Décision validée
le 8 décembre : recherche proactive en lecture seule et plafonnée. Contraintes : rien de
payant, toutes plateformes, tout configurable et relu à chaud, reprise après un crash.

## Décision

1. **Module `estran.core.proactif`, appelé par le travailleur.** Quand la boucle n'a pas de
   carte (`executer_une_carte` rend `None`), le travailleur demande une session à
   `RechercheProactive.lancer`, une seule à la fois quel que soit `boucles_simultanees`. La
   session est un petit cycle « appel de modèle, outils » à part, pas une carte de la boucle
   agentique : elle n'a ni validation, ni curation, ni approbation à attendre, et ne doit
   jamais prendre la place d'une vraie carte.
2. **Configuration `config/proactif.yaml`**, relue à chaud, schéma publié : interrupteur
   général, réglages par agent (`actif`, `budget_quotidien`, `projets`) et par projet
   (`actif`, `themes`, `budget_quotidien`). Un thème a un sujet, des consignes et des sources
   de départ. Sans thème, aucune session : livrée vide, la fonction est inerte.
3. **Lecture seule par construction (EF-PRO-02).**
   - `categories` n'admet que `lecture` et `reseau` (la validation refuse toute autre) ; seuls
     les outils dont toutes les catégories déclarées y sont, sans `approbation_requise`, et
     que `politique.yaml` permet à l'agent et au projet, sont présentés au modèle. Tout autre
     appel est refusé sans être exécuté. Un outil MCP n'entre que si sa configuration lui
     donne ces catégories.
   - La politique est évaluée pour chaque action : `interdit` refuse ; `approbation` refuse
     aussi (une session ne peut pas attendre), sauf pour les catégories de
     `sans_approbation`, par défaut `reseau`, sans quoi la règle livrée (`reseau:
     approbation`) rendrait la recherche web impossible. Un doute du contrôleur indépendant
     refuse toujours. `sans_approbation: []` applique la politique telle quelle.
   - **Liens connus seulement** (activé par défaut) : une adresse passée à un outil réseau
     doit déjà être apparue dans la session (résultats de recherche, pages lues, sources du
     thème). Le modèle ne peut donc pas fabriquer une adresse qui porterait des données
     (exfiltration par requête GET après une injection dans une page). Le texte d'une
     recherche web, lui, part vers le moteur choisi dans `outils.yaml` ; c'est le risque
     résiduel, accepté.
4. **Plafonds (EF-PRO-03).** Table `session_proactive` dans `agent.db` (migration agent
   `0005`) : coût et tokens mis à jour après chaque appel de modèle. Le budget quotidien
   dédié (jour local, défaut 0,20 par agent) se lit dans les sessions du jour, en cours
   comprises ; un projet peut avoir le sien en plus. Les plafonds de `budgets.yaml`
   s'appliquent aussi (appels comptés par `GenerateurBudgete` comme tous les autres).
   Nombre de tours borné (`tours_max`, le dernier sans outils pour obtenir le rapport),
   intervalle minimal entre deux sessions, niveau de modèles `leger` par défaut. Le thème
   choisi est celui qui n'a pas été exploré depuis le plus longtemps.
5. **Arrêt dès qu'une carte devient éligible (EF-PRO-03).** Nouvelle opération du kanban
   `eligible(agent, projet)` (même requête que `prendre_prochaine`, sans verrou), vérifiée
   avant chaque tour. Le travailleur interrompt la session à toute commande du superviseur
   (message, rechargement, suspension, arrêt) ; le réveil périodique de 5 min ne
   l'interrompt que si une carte est vraiment éligible. Un appel de modèle en cours est
   alors abandonné (son coût éventuel n'est pas compté dans la session).
6. **Rapport et propositions (EF-PRO-04).** Nouvelle opération du kanban
   `consigner(carte, agent)` : crée une carte directement « Terminé » (rapport d'un travail
   fait hors boucle) ou « Bloqué » (proposition), sans passer par la machine d'états d'une
   boucle. Chaque session, même interrompue ou échouée, laisse un rapport « Terminé » :
   synthèse, sources, actions, coût. Les propositions (au plus `propositions_max`, seulement
   si la session a abouti) deviennent des cartes « Bloqué », filles du rapport, motif
   `[proposition] …` : le propriétaire les débloque pour les accepter (elles deviennent
   « À faire ») ou les annule pour les refuser. Aucun nouvel état de carte ni nouvelle
   transition : l'interface, Telegram et la CLI savent déjà le faire. Une session restée
   « en cours » après un arrêt brutal est close au démarrage suivant, avec son rapport.
7. **Contrats.** `Kanban` passe en 0.3.0 (ajout de `eligible` et `consigner`, compatible) ;
   nouveau contrat `SessionsProactives` 0.1.0 (module `proactif.sqlite`). Commande
   `estran proactif verifier|sessions|schema`.

## Conséquences

- Le rapport n'a pas de reçu de boucle (EF-KAN-08) : coût, tours et sources sont dans la
  session et dans la description de la carte.
- Une proposition « Bloqué » se distingue d'une carte bloquée par une panne par son motif et
  par son parent ; une vue dédiée dans l'interface reste à faire (lot 5).
- Le contrôleur indépendant n'est consulté que si `politique.yaml` autorise déjà la
  catégorie ; avec `sans_approbation: [reseau]`, la lecture du web passe sans lui. Le
  propriétaire qui veut plus strict met `sans_approbation: []` et autorise `reseau` pour
  l'agent dans `politique.yaml`.
- Une délégation ou une carte partagée du lot 6 réveille l'agent (`TravailleurAgent.reveiller`)
  et déclenche la même vérification d'éligibilité que le réveil périodique.
