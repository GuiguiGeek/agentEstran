# ADR 0064 : navigation, l'usage courant d'abord et « Paramètres et technique » à part

- Statut : proposée
- Date : 2026-12-11

## Contexte

L'en-tête alignait seize entrées au même niveau : le travail quotidien (agents, kanban,
tâches planifiées) côtoyait le débogage, le journal, l'observation, la machine et les fichiers
de configuration. Guillaume a demandé que le menu ne montre que ce qui sert à l'usage, la partie
technique étant rangée dans un sous-menu dédié, sur le modèle de Claude, AnythingLLM et
LM Studio. Les maquettes « Accueil » et « Paramètres et technique » ont été validées le
11 décembre.

## Décision

- **Barre latérale** à partir de 64rem (en-tête empilé en dessous, pour la refusion à
  320 px) : marque, bouton « Nouvelle demande », puis la navigation principale.
- **Navigation principale** réduite à six entrées : Accueil, Travaux en cours (kanban),
  Tâches planifiées, Connaissances, Bible des projets, Agents.
- **Accueil** (`#/`) : la zone de demande (ADR 0059), « En attente de vous » (demandes
  d'approbation et lien vers les propositions de la recherche proactive), puis les fiches des
  agents avec leurs actions (EF-GUI-04 : deux clics au plus). La page **Agents** (`#/agents`)
  garde l'état du superviseur et les fiches.
- **Paramètres et technique** (`#/parametres`) en bas de la navigation, avec le nombre
  d'alertes ouvertes. Quand on est dans cette partie, une sous-navigation s'ouvre en trois
  groupes : Utilisation (apparence, agents, modèles, budgets, règles d'approbation,
  installation et canaux, recherche proactive), Données (sauvegardes, sources du RAG),
  Technique (tableau de bord, coûts, machine, observation, journal, débogage, alertes,
  fichiers de configuration). La page elle-même liste ces groupes avec une phrase par lien.
- Les chemins existants ne changent pas (liens, favoris, tests) ; seuls l'accueil et le titre
  du kanban (« Travaux en cours », « Travaux de <agent> ») sont renommés.
- Les filtres de la bible et le formulaire du dépôt distant passent sur la grille de l'ADR 0063
  (recherche en premier, filtres sur une ligne).

## Conséquences

- Une seule navigation, toujours au même endroit (RGAA 12.3) ; la sous-navigation n'apparaît
  que dans la partie « Paramètres et technique », `aria-current` marque la page ouverte.
- Le plan du site reste exhaustif, y compris les pages hors navigation (Propositions).
- Non retenu : masquer entièrement la partie Technique par un réglage (choix de Guillaume,
  11 décembre).

## Complément : récents et budget du mois

Guillaume a demandé les deux autres extras des maquettes. La route `GET /api/menu` rend les
cinq dernières demandes du propriétaire (cartes de premier niveau, hors propositions et cartes
annulées, triées par identifiant ULID) et la dépense du mois face au plafond mensuel global de
`budgets.yaml` (`null` sans plafond). La barre latérale les montre sous la navigation : une
navigation « Récents » (chaque lien ouvre les travaux de l'agent) et une jauge `<meter>`
« Ce mois », dite en texte (« 2,66 $ sur 20,00 $ »). Relue chaque minute et à chaque
changement du kanban.
