# Recette du lot 7 : consolidation

Le lot 7 ferme les exigences restées sans test et ajoute ce que le plan lui réserve :
connecteur e-mail du RAG (EF-RAG-02), jeu de tâches de référence complet (EF-QUA-06), audit
RGAA (EF-ACC-10), outils d'endurance et de charge pour le Raspberry Pi (EF-QUA-02). Il est
livré en plusieurs pull requests ; ce rapport est tenu à jour par chacune.

## Matrice de traçabilité

`tests/recette/test_tracabilite.py` contrôle désormais tous les lots (ADR 0046) : toute
exigence DOIT a un test qui la cite ou un scénario documenté, sauf les écarts de `ECARTS`.

Au début du lot : 27 exigences DOIT sans test. Après la première pull request : 11 ; après
la deuxième (RAG) : 5.

| Exigence | Écart | Suite |
| --- | --- | --- |
| EF-QUA-03 | Les décisions de la bible ne sont pas consultables depuis le tableau de bord. | PR interface du lot 7. |
| EF-GUI-03 | La configuration ne se modifie pas par formulaires. | PR interface. |
| EF-GUI-04 | Actions fréquentes en deux clics depuis l'accueil non vérifiées. | PR interface. |
| EF-GUI-05 | Pas de confirmation nommant ce qui sera supprimé hors du kanban. | PR interface. |
| EF-GUI-06 | Système de composants unique non vérifié par un test. | PR interface. |

## Fermés par la première pull request

- EF-ROUT-01 : niveaux paramétrables en nombre et en nom (ADR 0046).
- EF-PLT-02 : un outil d'une autre plateforme est signalé, désactivé, et n'empêche rien.
- EF-ROUT-06, EF-BIB-01, EF-CUR-01, EF-CUR-02, EF-CMP-01, EF-CMP-05, EF-CMP-06, EF-RAG-05,
  EF-MON-04, EF-MOD-09 : déjà tenues, désormais vérifiées par un test qui les cite.
- EF-QUA-04 : accès réseau recensés module par module, envois facultatifs coupés par défaut.
- EF-QUA-05 : français par défaut (configuration, interface, notifications, bible).
- EF-TDB-02 : une carte créée hors de l'interface apparaît en moins de 2 s (Playwright).
- EF-TDB-08 : interface en français, thèmes clair et sombre (Playwright).

## Fermés par la deuxième pull request (RAG, ADR 0047)

- EF-RAG-02 : connecteur e-mail IMAP en lecture seule (`estran rag indexer --email`).
- EF-RAG-03 : surveillance des sources par l'agent : fichiers et dépôts toutes les
  5 minutes, e-mail toutes les heures, sites web chaque jour.
- EF-RAG-09 : chaque extrait porte sa date d'indexation, et l'outil demande au modèle de
  citer ses sources.
- EF-RAG-10 : `estran rag retirer <source>` retire toutes les portions d'une source.
- EF-RAG-12 : formulaire « Tester une requête » dans la vue RAG du tableau de bord.
- EF-RAG-13 : un nouveau modèle d'embedding est revectorisé en tâche de fond, l'ancien index
  servant jusqu'à la bascule.

## Ce qui demande le matériel ou les comptes du propriétaire

Rien de ceci n'est simulé ni déclaré réussi par la recette :

- **Raspberry Pi 5** : performances (`evals/performance/mesurer.py`), RAM sous 1 Go pour
  2 agents (EF-QUA-02), Raspberry Pi OS 64 bits, rappel@10 et latence du RAG (ET-RAG-03, 05).
- **Endurance de 72 h** avec un vrai modèle : compaction, crash provoqué, reprise sans action
  en double.
- **Lecteurs d'écran** (NVDA, VoiceOver, Orca) : contrôle manuel du RGAA.
- **Clés WebAuthn** réelles (clé de sécurité, empreinte, téléphone).
- **Clé d'un fournisseur de modèles** pour le jeu de tâches de référence rejoué en vrai.
- **Boîte e-mail** IMAP pour un essai réel du connecteur.
