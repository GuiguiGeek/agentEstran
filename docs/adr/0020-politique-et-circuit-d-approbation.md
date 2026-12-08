# ADR 0020 : politique d'approbation, permissions d'outils et circuit d'approbation

- Statut : proposée
- Date : 2026-12-08

## Contexte

Au lot 1 (ADR 0008), la politique est figée (lecture autorisée, tout le reste attend) et
« remettre la carte En cours » vaut approbation. Le lot 4 demande une règle par catégorie
d'action, paramétrable par agent, projet et outil, la plus restrictive l'emportant (EF-HUM-01,
02) ; un contrôle indépendant du modèle exécutant (EF-HUM-03, ET-SEC-05) ; une demande
complète avec Approuver, Refuser ou Modifier (EF-HUM-04) ; l'expiration valant refus
(EF-HUM-05) ; des outils permis par agent et par projet (EF-OUT-02) ; un journal des
approbations à ajout seul chaîné par empreintes (ET-SEC-09).

## Décision

1. **Catégories** (`CategorieAction`) : lecture, écriture (dossiers de travail),
   modification de fichiers (hors bac à sable), suppression, exécution, réseau, envoi externe,
   publication, dépense, identifiants. Un outil les déclare dans `decrire()["categories"]`
   (l'ancien `risque` reste lu) ; sans catégorie, il est traité comme à risque.
2. **`politique.yaml`, relu à chaud** : règles générales, par agent, par projet et par outil
   (`autorise`, `approbation`, `interdit`) ; la plus restrictive gagne, un agent ne peut donc
   pas assouplir une règle générale. Listes `outils_autorises` / `outils_interdits` générales,
   par agent et par projet ; un outil non permis n'est pas présenté au modèle et son appel
   est refusé.
3. **Contrat `PolitiqueApprobation` 0.2.0** : `evaluer` rend une `Evaluation` (décision,
   motif, catégories, avis du contrôleur), et `outil_permis` filtre les outils.
4. **Contrôleur indépendant** : pour une action à risque que les règles autorisent, le modèle
   du rôle `controle` (nouveau rôle facultatif de `roles.yaml`, livré sur un modèle d'une
   autre famille que l'exécutant) reçoit seulement la consigne de la carte, l'action et les
   règles. « Conforme » laisse passer ; « douteux », « non conforme », une réponse illisible
   ou un contrôleur injoignable envoient l'action au propriétaire. La lecture n'est pas
   contrôlée.
5. **Circuit** : quand la boucle attend (action, action inconnue après panne, validation
   humaine, confirmation de budget), elle crée une `DemandeApprobation` (action, paramètres
   masqués, catégories, raison, carte, coût, conséquences, expiration) dans le registre
   partagé, l'envoie au canal et passe à une autre carte. Le superviseur reçoit la réponse,
   l'enregistre et remet la carte « En cours » ; la boucle reprise lit la réponse :
   - approuvée : l'action est exécutée ;
   - refusée, expirée ou modifiée : l'action n'est pas exécutée, son résultat dit pourquoi au
     modèle ; « modifier » dépose en plus la consigne comme message du propriétaire ;
   - pour une validation humaine, un refus vaut verdict négatif (escalade) ; pour une
     confirmation de budget, il bloque la carte.
   Remettre la carte « En cours » à la main reste une approbation (compatibilité lot 1),
   inscrite au registre avec le canal `kanban`.
6. **Expiration** : `expiration_approbation_minutes` (24 h par défaut) ; le superviseur fait
   expirer les demandes échues toutes les 30 s.
7. **Journal chaîné** : chaque demande, réponse et expiration ajoute une ligne à
   `journal_controle` dont l'empreinte est le SHA-256 de l'empreinte précédente et du contenu
   canonique ; `estran controle journal` signale une ligne modifiée, retirée ou déplacée.
   Les demandes vivent dans `commun.db` (ADR 0019) : la table `approbation` d'`agent.db`
   prévue à l'étape 1.1 reste inutilisée et sera retirée par une migration ultérieure.

## Conséquences

- Les actions mutantes du journal d'actions (statuts successifs) ne sont pas chaînées : seul
  le journal des approbations l'est pour l'instant.
- Le contrôleur ajoute un appel de modèle par action à risque autorisée ; il est désactivable
  (`controleur.actif`) ou limitable par catégorie.
- Les outils de base, MCP et le bac à sable (EF-OUT-03 à 05) restent à faire dans le lot 4 :
  cette décision fixe ce qu'ils doivent déclarer.
