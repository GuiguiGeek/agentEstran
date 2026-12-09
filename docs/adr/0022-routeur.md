# ADR 0022 : routeur de complexité

- Statut : proposée
- Date : 2026-12-08

## Contexte

Chaque carte doit être classée dans un niveau avant exécution (EF-ROUT-01), d'abord par des
règles déclaratives (EF-ROUT-02), sinon par un modèle de classement qui rend un niveau et une
confiance (EF-ROUT-03). Le propriétaire doit pouvoir forcer un niveau ou un modèle par carte,
projet ou agent (EF-ROUT-08). Un échec relance la carte au niveau supérieur, dans la limite
d'un plafond (EF-ROUT-05, 06), et chaque décision est journalisée (EF-ROUT-09). Au lot 1, la
boucle prenait le niveau de la carte ou « standard », et seule une validation négative
escaladait.

## Décision

1. **`routage.yaml`, relu à chaud** : règles ordonnées (`nom`, `niveau`, conditions `si`),
   section `forcer` par projet et par agent, `seuil_confiance` (0,6), `niveau_par_defaut`,
   `classement_par_modele`, `plafond_escalades` (2, appliqué au kanban à chaud).
2. **Conditions d'une règle**, toutes celles renseignées devant être vraies : mots-clés,
   étiquettes `#xxx` de la carte (elles tiennent lieu de « type de carte », qui n'existe pas
   comme champ), projets, agents, taille estimée en tokens, sous-carte ou non, outils
   mentionnés, nombre minimal de critères. La première règle vraie l'emporte.
3. **Ordre de décision** (`RouteurRegles`, contrat `Routeur` 0.2.0) : niveau déjà porté par
   la carte (choisi par le propriétaire, un classement précédent ou une escalade), puis mots-
   clés `#niveau:<niveau>` et `#modele:<nom>` dans la carte, puis `forcer`, puis règles, puis
   modèle du rôle « classement » en sortie JSON. Sous le seuil de confiance, on monte d'un
   niveau ; une sortie mal formée ou un modèle injoignable donnent le niveau par défaut.
4. **Modèle forcé** : `AppelModeles.generer_pour_modele(nom)` (le modèle puis ses replis) ;
   un nom inconnu est une erreur permanente qui bloque la carte avec le motif.
5. **Fenêtre de contexte** (spécifications 6.2) : `generer_pour_niveau` écarte les modèles
   dont la fenêtre ne couvre pas le contexte estimé plus un quart de leur sortie maximale ;
   si aucun ne la couvre, la chaîne reste entière. Le tri par budget restant n'est pas fait :
   les plafonds de carte (ADR 0019) arrêtent déjà la boucle.
6. **Escalade** : en plus de la validation négative, `erreurs_outils_avant_escalade` (3,
   section `boucle:` d'`estran.yaml`) erreurs d'outil d'affilée (outil inconnu, paramètres
   illisibles, exception) relancent la carte au niveau supérieur par la même voie
   (`conclure_validation` négatif, avec le résumé de l'échec). Un refus du propriétaire ou de
   la politique ne compte pas. Escalades épuisées : carte « Bloqué » et propriétaire notifié.
   Le coupe-circuit (absence de progrès) continue de suspendre l'agent (EF-HUM-09).
7. **Journal** : événement `routage.decision` (niveau, décideur, modèle forcé, confiance,
   motif, coût du classement) et `routage.escalade` ; la décision figure dans le reçu de la
   boucle (`Recu.routage`), à côté du coût et du verdict.
8. **Essai** : `estran controle router "<titre>"` montre la décision des forçages et des
   règles, sans appeler de modèle.

## Conséquences

- Les niveaux restent `leger`, `standard`, `expert` : les rendre paramétrables en nombre et
  en nom (EF-ROUT-01) demande de changer l'énumération `Niveau`, `roles.yaml` et le registre ;
  c'est reporté.
- Les suggestions de règles tirées de l'historique (EF-ROUT-10, DEVRAIT) attendent le
  monitoring (lot 5), qui disposera des reçus.
- Une sous-carte issue d'un plan (lot 6) est classée pour elle-même (EF-ROUT-07) : c'est
  déjà le cas, chaque carte passant par le routeur.
