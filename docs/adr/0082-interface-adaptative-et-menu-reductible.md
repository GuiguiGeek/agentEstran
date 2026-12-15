# ADR 0082 : interface adaptative et menu réductible

- Statut : proposée
- Date : 2026-12-15
- Demande : Guillaume, 15 décembre (six corrections de l'interface, points 1 et 2)

## Contexte

La barre latérale (ADR 0064) n'existait qu'à partir de 64rem. En dessous, `.entete` devenait
un bandeau qui empilait marque, navigation, recherche, conversations récentes, budget et état
du superviseur : à 390 px de large, le contenu commençait à 873 px, hors de l'écran d'un
téléphone. Le menu ne pouvait pas non plus se réduire pour laisser la place au contenu.

## Décision

1. **Trois paliers** (`ui/src/composants/Coquille.tsx`, `useLargeur`) :
   - **téléphone** (moins de 40rem) : barre du haut compacte et collée (bouton « Ouvrir le
     menu », logo, « Nouvelle conversation ») ; la navigation complète s'ouvre dans un
     **tiroir** (fenêtre modale de react-aria-components : focus contenu, Échap referme, le
     focus revient au bouton ; suivre un lien referme le tiroir et place le focus sur le titre
     de la page) ;
   - **tablette** (40 à 64rem) : barre latérale **réduite en rail d'icônes** par défaut ;
   - **bureau** (64rem et plus) : barre latérale complète par défaut.
2. **Menu réductible** : un bouton « Réduire le menu » / « Déplier le menu » en haut de la
   barre. En rail, chaque entrée garde son libellé comme nom accessible (`aria-label`) et
   l'affiche dans une **info-bulle** au survol et au focus (`Tooltip` de react-aria-components :
   masquable par Échap, survolable, RGAA 10.13). Les conversations récentes deviennent un lien
   « Toutes les conversations » ; le compteur d'alertes reste sur « Paramètres et technique ».
3. **Choix mémorisé par appareil** (choix de Guillaume) : `localStorage`, clé `estran.menu`
   (`reduit` ou `deplie`), et non dans les réglages communs : on peut vouloir le rail sur un
   portable et le menu complet sur un grand écran. Sans choix, le palier décide.
4. **Kanban sur téléphone** : chaque colonne se replie (titre de niveau 2 contenant un bouton
   `aria-expanded`) ; « En cours », « En attente d'approbation » et « Bloqué » sont ouvertes au
   départ.
5. **Logo** dessiné aux couleurs du thème (jetons), en tête de la barre.

## Conséquences

- `ui/e2e/responsive.spec.ts` vérifie les trois paliers, le tiroir au clavier, les info-bulles,
  la mémorisation, l'absence de défilement horizontal à 320 px (RGAA 10.11) et axe-core sur
  téléphone, rail et bureau.
- L'assistant de premier lancement garde son propre `.entete` : le style de barre latérale
  reste limité à `.coquille > .entete`.
- L'équipage (ADR 0083) prendra place dans la barre du haut sur téléphone et dans la barre
  latérale ailleurs.
