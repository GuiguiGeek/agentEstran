# ADR 0008 : boucle agentique, points de reprise et journal d'actions

- Statut : proposée
- Date : 2026-12-08

## Contexte

L'étape 1.5 doit livrer une boucle qui traite les cartes sans arrêt et survit à un crash ou
à une coupure sans faire une action deux fois (EF-QUA-01). Les spécifications techniques
(6.1) fixent sept étapes, chacune précédée de l'écriture d'un point de reprise, un journal
d'actions avec clé d'idempotence (ET-BCL-01), la lecture des messages du propriétaire au
prochain appel de modèle (ET-BCL-03) et un détecteur de non-progrès qui déclenche le
coupe-circuit (ET-BCL-04). Le noyau ne doit pas dépendre de la persistance (ET-ARC-01).

## Décision

1. **Nouveau contrat `JournalBoucle` 0.1.0** (`estran.interfaces.stockage`) : ouvrir et
   clore une boucle, écrire et relire les points de reprise, archiver les tours, journal
   d'actions. Implémentation SQLite `journal_boucle.sqlite` dans `estran.modules`, sur les
   tables déjà prévues par l'étape 1.1 (`boucle`, `tour`, `point_reprise`, `action`). Le
   contenu (contexte, messages, résultats, reçu) va dans le magasin d'objets. Migration
   `0003` : `boucle.motif` et `boucle.recu` ; `version_schema` de `agent.db` passe à 3.
2. **Boucle dans le noyau** (`estran.core.boucle`), construite sur les contrats `Kanban`,
   `JournalBoucle`, `Validateur`, `Outil`, `PolitiqueApprobation` et, en option, `Routeur`,
   `Compacteur`, `Curateur`, `Canal`. Les appels de modèles passent par `AppelModeles`
   (réessais et repli, ADR 0003).
3. **Points de reprise** : un point par étape, et pendant les tours un point dès que la
   réponse du modèle arrive (avant toute exécution d'outil) puis un point après les
   outils. Le point porte tout l'état : messages, compteurs, coût, état du détecteur. Un
   redémarrage reprend après la dernière étape terminée ; la boucle d'une carte reste
   « en cours » dans le journal tant qu'elle n'est pas close, c'est ainsi qu'une carte reprise
   (bail expiré) retrouve sa boucle.
4. **Idempotence** : la clé d'une action est dérivée de la boucle, du rang du tour, de la
   position de l'appel et de ses paramètres. Comme la réponse du modèle est sauvegardée avant
   exécution, rejouer un tour redonne les mêmes clés. Statuts : prévue, en cours, faite,
   échouée, inconnue ; une action faite rend son résultat archivé au lieu d'être refaite.
   Au redémarrage, une action « en cours » devient « inconnue » : si l'outil sait vérifier
   (méthode facultative `verifier`), il tranche ; sinon la carte attend le propriétaire.
   La clé est transmise à l'outil (`contexte["cle"]`) pour les API qui acceptent une clé
   d'idempotence.
5. **Attendre le propriétaire sans bloquer l'agent** : action à approuver, action inconnue
   ou validation humaine font passer la carte « En attente d'approbation », boucle ouverte.
   Remettre la carte « En cours » vaut approbation ; la bloquer ou l'annuler vaut refus.
   Une action inconnue approuvée n'est jamais refaite automatiquement : le modèle est
   prévenu qu'elle a peut-être eu lieu et doit vérifier. Le circuit d'approbation complet
   (canaux, expiration, contrôleur indépendant) arrive au lot 4.
6. **Politique par défaut prudente** tant que le lot 4 n'est pas là : un outil déclaré
   `risque: lecture` passe, tout autre attend l'approbation.
7. **Coupe-circuit** (`estran.core.non_progres`) : même appel d'outil (mêmes paramètres)
   demandé N fois dans la boucle (3 par défaut, le N-ième n'est pas exécuté), ou M tours
   d'affilée sans élément nouveau (5 par défaut). Son état voyage dans le point de reprise.
   Coupe-circuit, budget atteint ou erreur permanente : la carte passe « Bloqué » avec le
   motif, le propriétaire est notifié et la boucle est close avec son reçu. La suspension
   de l'agent lui-même relève du superviseur (étape 1.6).
8. **Validation** : `ValidateurModele` par défaut, sur le rôle `validation` du registre
   (modèle distinct de l'exécutant). Mode « tests » : traité comme l'auto-évaluation en
   attendant le bac à sable. Un refus passe par `conclure_validation`, qui escalade ; la
   carte est libérée et la tentative suivante, au niveau supérieur, reçoit le motif du refus.
9. **Erreurs temporaires** (modèles indisponibles, conflit) : la boucle reste ouverte, la carte
   est libérée et le résultat est `EN_COURS` ; au superviseur d'espacer les relances.
10. **Messages d'outils** : `MessageModele` gagne `appels_outils` et `id_appel`, traduits au
    format OpenAI par l'adaptateur LiteLLM, pour renvoyer au modèle ses appels et leurs
    résultats.
11. **Configuration** : section `boucle:` d'`estran.yaml` (tours maximum, seuils du
    coupe-circuit, durée du bail, taille maximale d'un résultat d'outil, seuil de compaction).

## Conséquences

- Pas d'action en double après un crash, au prix d'un point de reprise par tour (un petit
  objet JSON dédoublonné par le magasin) ; le coût est négligeable devant un appel de modèle.
- Les messages du propriétaire encore en file au moment d'un crash sont perdus ; une fois
  lus, ils sont dans le point de reprise. Les canaux du lot 4 devront accuser réception après
  lecture.
- Les crochets bloc projet, compaction et curation sont en place ; leur contenu arrive aux
  lots 2 et 3.
- Le superviseur (1.6) appelle `executer_une_carte` en boucle, attend quand elle renvoie
  `None` ou `EN_COURS`, et suspend l'agent sur un coupe-circuit.
