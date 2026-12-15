# ADR 0081 : icônes marines de l'interface

- Statut : proposée
- Date : 2026-12-15
- Demande : Guillaume, 15 décembre (six corrections de l'interface, point 6)

## Contexte

L'interface n'avait aucune icône : seul le logo de l'application de bureau
(`desktop/icones/estran.svg`) évoquait l'estran. Les corrections demandées le 15 décembre
(menu réductible aux icônes, état des agents, liens vers les fichiers) en ont besoin, et
Guillaume veut une iconographie qui reste dans le champ lexical de la mer.

Les jeux libres connus (Lucide, Tabler…) n'ont pas ces métaphores et ajouteraient une
dépendance. Les icônes doivent suivre les cinq thèmes, les couches de contraste et le mode
couleurs forcées, et ne jamais porter seules un sens (RGAA 1.2, 6.2, 11.9).

## Décision

1. **Jeu maison** dans `ui/src/icones/` : `chemins.ts` (un tracé par icône, grille de 24 px)
   et le composant `Icone`. Dessins originaux, sous la licence Apache 2.0 du dépôt, sans
   dépendance.
2. **Dessin au trait** de 1,75 px, extrémités arrondies, couleur `currentColor`, taille en
   `em` (classe `.icone`) : l'icône prend la couleur et la taille du texte qu'elle accompagne,
   donc les thèmes, le contraste élevé, les couleurs forcées et l'agrandissement du texte
   s'appliquent sans réglage propre.
3. **Toujours décorative** : `aria-hidden="true"` et `focusable="false"`. Le sens vient du
   texte visible ou du nom accessible (`aria-label`) du contrôle. Un test de conformité refuse
   un lien ou un bouton dont le seul contenu est une icône sans `aria-label`.
4. **Métaphores** (validées par Guillaume le 15 décembre) : bouteille à la mer = nouvelle
   conversation, cabane sur pilotis = Accueil, voilier = Travaux en cours, horloge des marées
   = Tâches planifiées, nautile = Connaissances, carte marine = Bible des projets, crabe =
   Agents, barre à roue = Paramètres, rose des vents = Tableau de bord, coquille
   Saint-Jacques = Coûts, hélice = Machine, longue-vue = Observation, livre de bord = Journal,
   nasse = Débogage, ancre = Sauvegardes, coffre = Emplacement des données, phare = Alertes.
   États : vagues = au travail, pavillon = attend votre accord, rocher = bloqué, lune = au
   repos, arrivée au port = terminé. Les commandes génériques (ouvrir, télécharger, dossier,
   rechercher, réduire, fermer) gardent leur forme usuelle pour rester reconnaissables.

## Conséquences

- La navigation principale, « Nouvelle conversation » et « Paramètres et technique » portent
  leur icône à côté du libellé, qui reste affiché.
- Le menu réduit (ADR 0082), l'équipage (ADR 0083) et les liens de fichiers (ADR 0084)
  réutilisent ce jeu.
- Ajouter une icône : un tracé de plus dans `chemins.ts`, au trait, sans couleur (vérifié
  par `tests/conformite/test_icones.py`).
- Maquette de référence : https://claude.ai/artifact/LquNrwgbRF2PA7X3AeJS1k (plan de travail
  « Iconographie marine »).
