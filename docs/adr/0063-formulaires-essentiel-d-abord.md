# ADR 0063 : formulaires de configuration, l'essentiel d'abord

- Statut : proposée
- Date : 2026-12-11

## Contexte

Les pages de configuration (ADR 0049) dessinaient chaque clé du schéma comme un champ pleine
largeur, dans l'ordre du code, avec des libellés tirés des clés (« Frequence mois », « Cout
carte »), une aide terminée par « Clé : … » et des renvois aux exigences. Sur le premier essai
Windows, la tâche « revue-du-matin » occupait 2 400 px pour six valeurs utiles, ses consignes
étaient cachées dans un bloc replié et les champs des autres types de déclencheur (chemins,
canaux, secret) s'affichaient pour un horaire. L'horaire se tapait en cron brut.

Guillaume a validé des maquettes (audit, principes, déclencheur, modèle, nouvelle carte,
navigation) le 11 décembre.

## Décision

Le schéma reste la source des types et de la validation ; une **présentation** par fichier
(`ui/src/presentation/configuration.ts`) décide seulement de l'affichage :

1. **L'essentiel d'abord, le reste dans un seul volet « Réglages avancés » replié.** Est
   essentiel un champ obligatoire, un champ présent dans le fichier au chargement, ou un champ
   que la présentation déclare essentiel. Le placement est figé au chargement : un réglage ne
   saute pas d'un bloc à l'autre pendant la saisie. Le volet dit combien de réglages sont
   définis et s'ouvre de lui-même s'il contient une erreur. Un petit objet (quatre champs au
   plus, comme un plafond) s'affiche d'un bloc.
2. **Grille de 12 colonnes**, chaque champ à la largeur de son contenu (nombre 3, liste fermée
   4, texte 6, consignes 12), repassée en une colonne sous 40 rem.
3. **Collections en liste + fiche** : tâches planifiées, modèles, agents, thèmes proactifs.
   La liste résume chaque élément en clair (« Du lundi au vendredi à 8 h · active ») et marque
   ceux à corriger ; la fiche de l'élément choisi s'affiche à côté.
4. **Contrôles dédiés** : horaire en jours + heure traduits en cron (`SaisieHoraire`, repli en
   cron brut si l'expression n'a pas la forme « m h * * jours ») ; priorité en boutons radio ;
   listes fermées à choix multiple en boutons à bascule ; listes de textes en étiquettes.
5. **Champs selon le type** : un déclencheur ne montre que les champs de son type.
6. **Français courant** : libellés propres ou tirés des clés avec accents et unité en clair
   (« Délai requête (secondes) ») ; aides sans « Clé : … » ni renvoi EF/ADR ; valeurs par
   défaut et options écrites en clair (« Par défaut (Lancer quand même) »).

Tout reste en React Aria : étiquettes visibles, groupes nommés, erreurs reliées, cibles de
44 px. Les pages ajoutées aux tests axe-core passent sur les huit thèmes.

## Complément (fenêtre « Nouvelle carte » et sources)

- La fenêtre de création de carte suit les mêmes principes : titre et consignes d'abord,
  agent, projet (proposé, saisie libre gardée), échéance (« Sous 4 heures »), critères,
  priorité ; niveau, budget, validation et sources dans « Réglages avancés ».
  `POST /api/agents/{agent}/cartes` accepte donc `niveau`, `budget`, `echeance` (durée
  relative, « 4h »), `mode_validation` et `sources`.
- `sources` (carte et modèle de carte des tâches planifiées) : adresses ou documents ajoutés
  en fin de consignes sous « Sources à consulter : ». Rien de plus côté agent : il les lit
  comme le reste des consignes.
- Les champs qui désignent un agent, un projet, un modèle du registre ou un niveau proposent
  les valeurs de l'installation (liste filtrée, saisie libre gardée).

## Conséquences

- Un fichier sans présentation propre profite déjà des points 1, 2, 4 et 6.
- Les libellés changent : un test ou une documentation qui cite un libellé (« Seuil alerte »)
  suit le nouveau (« Seuil d'alerte (part du plafond) »).
- Suites : formulaires écrits à la main (nouvelle carte, bible, connaissances, sauvegardes),
  listes déroulantes alimentées par l'installation (agents, projets, modèles du registre),
  champ « Sources à consulter » d'une tâche, puis nouvelle navigation (barre latérale et
  « Paramètres et technique »).
