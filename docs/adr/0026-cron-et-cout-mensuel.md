# ADR 0026 : expressions cron sans dépendance et coût mensuel estimé

- Statut : proposée
- Date : 2026-12-09

## Contexte

EF-PLA-01 demande des expressions cron ; EF-BUD-05 demande que chaque tâche planifiée affiche
une estimation de son coût mensuel. Les bibliothèques cron répandues ont connu des
changements de mainteneur et d'avenir incertain ; le projet limite ses dépendances depuis
les incidents de chaîne d'approvisionnement de 2026 (ADR 0003).

## Décision

1. **Analyseur cron maison** (`estran.core.cron`, une centaine de lignes) : cinq champs,
   valeurs, intervalles, pas, listes, noms anglais des mois et des jours, 0 et 7 pour
   dimanche, raccourcis `@hourly` à `@yearly`, règle de cron « jour du mois OU jour de la
   semaine » quand les deux sont restreints. Recherche de l'échéance suivante par sauts
   (mois, jour, heure, minute) en heure murale, dans un fuseau nommé (`zoneinfo`) ou celui de
   la machine. Une échéance qui tombe dans l'heure sautée au printemps est tenue une heure
   plus tard ; l'heure répétée en automne ne déclenche qu'une fois. Une date impossible
   (31 février) rend « jamais » après cinq ans de recherche.
2. **Coût mensuel = occurrences sur 30 jours × coût d'une carte**, avec la source de chaque
   facteur affichée :
   - occurrences : calendrier cron compté sur les 30 prochains jours, 30 jours / intervalle,
     `frequence_mois` déclarée, ou nombre de déclenchements observés sur 30 jours ; 0 si
     inactif ; inconnue sinon ;
   - coût d'une carte : `cout_carte` déclaré, moyenne des 20 dernières cartes du déclencheur
     (registre de consommation, `GardienBudgets.cout_moyen_cartes`), moyenne des cartes de
     l'agent (`GardienBudgets.estimer_carte`), budget du modèle de carte ou plafond par carte
     (majorants), inconnu sinon.
   Le résultat est rapporté au plafond mensuel de l'agent ou de l'installation
   (`GardienBudgets.plafond_mensuel`). Le propriétaire est alerté une fois par version de la
   configuration si la somme dépasse ce plafond.
3. Affichage : `estran planification lister` (texte ou `--json`), `/declencheurs` sur
   Telegram, `GET /api/planification` pour l'interface.

## Conséquences

- Pas de syntaxe à six champs (secondes) ni de `L`, `W`, `#` : à ajouter si un besoin réel
  apparaît.
- L'estimation par historique ne reflète que les cartes déjà consommées ; tant qu'il n'y en a
  pas, le majorant (plafond par carte) surestime volontairement.
