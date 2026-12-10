# ADR 0060 : tâches planifiées en clair, créées et modifiées depuis l'interface

- Statut : proposée
- Date : 2026-12-10

## Contexte

La page « Tâches planifiées » listait les déclencheurs de `planification.yaml` sans bouton pour
en créer un ni fiche détaillée. Guillaume ne pouvait pas savoir ce que fait l'exemple
`revue-du-matin` : ses consignes (le modèle de la carte créée) n'apparaissaient que dans un
bloc replié de la page Configuration, et l'horaire n'était donné qu'en cron.

## Décision

1. **Dire d'abord ce que la tâche fera.** Chaque tâche de la liste et sa fiche
   (`#/planification/<nom>`) commencent par la carte créée, les consignes données à l'agent,
   les critères, l'agent, le projet, la priorité, le délai, puis quand elle se lance et la
   prochaine fois, en français courant (« Du lundi au vendredi à 8 h (heure de Paris) »). Une
   tâche désactivée le dit (« Jamais : tâche désactivée »). Le type, le cron, le coût et les
   compteurs passent dans un bloc « Détails techniques ».
2. **Créer et modifier sans YAML** (`#/planification/nouvelle`, bouton « Modifier ») : titre,
   consignes, critères, agent, projet, priorité, délai ; lancement « certains jours à heure
   fixe » (jours et heure, composant `SaisieHoraire` partagé avec la refonte des formulaires),
   « à intervalle régulier » ou « seulement quand je la lance ». Les types d'événements
   (fichier, webhook, message) gardent leurs réglages, modifiables dans Configuration. Boutons
   « Activer » ou « Désactiver », « Lancer maintenant », « Supprimer » (confirmé).
3. **Écriture par le même chemin que Configuration** (ADR 0049) : routes
   `GET|POST /api/planification/declencheurs`, `PUT|DELETE …/{nom}`, `PUT …/{nom}/actif`
   (`api/taches.py`), validées par le modèle de `planification.yaml`, commentaires du fichier
   gardés, version précédente dans `config/.precedent/`. Le superviseur relit le fichier à
   chaud ; les définitions se lisent même superviseur arrêté.

## Conséquences

- Une tâche se comprend sans ouvrir de fichier, et se crée en un formulaire.
- Les erreurs de validation remontent en français avec le champ concerné.
- Les champs propres aux déclencheurs d'événements restent dans Configuration, pour ne pas
  charger le formulaire courant.
