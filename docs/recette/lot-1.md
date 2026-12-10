# Recette du lot 1 : socle

- Étape : 1.10 du [plan de développement](../plan-developpement.md)
- Date : 9 décembre 2026
- Référentiels : [spécifications fonctionnelles](https://claude.ai/artifact/XgD8e9Yksg5nfyaL523VJe)
  et [techniques](https://claude.ai/artifact/Fs9hkvAHekvzna9MTozQRb) du 8 décembre 2026,
  indexées dans [docs/exigences/exigences.yaml](../exigences/exigences.yaml)
- Décisions prises pendant la recette : [ADR 0032](../adr/0032-recette-du-lot-1.md)

## Verdict

Le lot 1 est **recevable sous réserve** des trois écarts listés plus bas et des essais qui
demandent le matériel du propriétaire. La recette a trouvé et corrigé deux défauts réels :

1. **Aucun point de sauvegarde automatique n'était créé en marche** (EF-SAV-02, EF-MOD-08,
   ET-CFG-03). Le superviseur en crée désormais à la fin de chaque carte, après chaque
   configuration rechargée et périodiquement.
2. **Une panne au moment de clore une carte laissait une carte « Terminé » sans reçu et une
   boucle ouverte pour toujours** (EF-KAN-08, EF-QUA-01). La boucle achève maintenant ces
   boucles orphelines au démarrage.

Elle a aussi ajouté ce qui manquait pour tenir des exigences DOIT : la page « Sauvegardes »
de l'interface (EF-SAV-03, EF-SAV-04) et des tests d'accessibilité ciblés (EF-ACC-07, 08, 09).

## Reprise par injection de pannes (EF-QUA-01, ET-BCL-01)

`tests/recette/test_injection_pannes.py` déroule une carte complète (deux actions externes,
l'une vérifiable, l'autre non, puis validation et reçu) en comptant chaque appel de la boucle
à ses dépendances réelles (kanban et journal SQLite, modèle, outils, validateur) : 36 points.
Pour chacun, il rejoue le scénario en tuant la boucle juste avant l'appel, puis juste après
qu'il a abouti, soit **72 pannes**, et relance la boucle comme le ferait le superviseur.

Invariants vérifiés après chaque panne : la carte finit « Terminé » avec une seule boucle et
un seul reçu ; l'action vérifiable a eu lieu exactement une fois ; l'action non vérifiable n'a
jamais été refaite, et quand elle a pu avoir lieu, le propriétaire a été consulté.

Premier passage : 8 pannes sur 72 en échec (du point 30, conclusion de la validation, au
point 34, clôture). Après correction : 72 sur 72. Un second test couvre l'annulation d'une
carte pendant qu'une boucle est ouverte.

Le crash réel d'un processus d'agent (SIGKILL), sa détection et sa relance par le superviseur
restent couverts par `tests/superviseur/test_bout_en_bout.py`, sur les trois systèmes.

## Multiplateforme

Workflow « Multiplateforme » lancé le 9 décembre sur `main`
([exécution 48215238959](https://github.com/GuiguiGeek/agentEstran/actions/runs/48215238959)),
premier passage hors Linux x64 :

| Plateforme | Résultat | Cause |
| --- | --- | --- |
| Linux arm64 | réussi | |
| Windows x64 | 2 échecs sur 716 | fins de ligne CRLF : tests du connecteur RAG et dépôt Git cloné avec `core.autocrlf` |
| macOS arm64 | 10 échecs sur 716 | Python préinstallé sans chargement d'extensions SQLite (sqlite-vec) |
| macOS x64 | 10 échecs sur 716 | même cause |

Aucun échec ne touche le lot 1 ; tous viennent du RAG (lot 3). Corrections : le connecteur
de dépôts lit les fichiers tels qu'ils sont dans Git (`core.autocrlf=false`), les tests
écrivent leurs fixtures en LF, et la matrice impose un Python géré par uv
(`UV_PYTHON_PREFERENCE=only-managed`), ce que le README recommande désormais sur macOS. Le
démarrage automatique réel (EF-PLT-03) a réussi sur Windows et macOS.

## Mesures de performance (spécifications techniques 13.3)

Prototype `evals/performance/mesurer.py`, sans réseau ni coût (modèle simulé, portions
synthétiques). Machine de la recette : conteneur Linux x86-64, 4 cœurs, Python 3.12.

| Mesure | Résultat | Cible PC | Cible Pi 5 |
| --- | --- | --- | --- |
| Démarrage jusqu'au tableau de bord (superviseur, 2 agents, API et page) | 1,3 s | < 5 s, atteint | < 15 s, à mesurer |
| RAM du cœur hors modèles, 2 agents | 328 Mo (superviseur 113, agents 107 chacun) | < 600 Mo, atteint | < 1 Go, à mesurer |
| Surcoût du harnais par tour, hors modèle | 21 ms | < 100 ms, atteint | < 300 ms, à mesurer |
| Recherche RAG hors reranking, 100 000 portions | 794 ms (vectoriel 75 ms, plein texte flou 718 ms) ; 65 ms sur 10 000 | < 500 ms, **manqué** | < 2 s, à mesurer |
| Embedding | non mesuré : modèle non téléchargeable depuis le conteneur | > 100 portions/s | > 10 portions/s |
| Pause d'un point de sauvegarde | 0,02 s (incrémental), 0,02 s (complet, 2 000 cartes) | < 5 s, atteint | < 15 s, à mesurer |

Les cibles PC sont confirmées avec une large marge, sauf la recherche RAG sur 100 000
portions : le niveau plein texte flou (FTS5 trigram puis RapidFuzz) prend 718 ms. Le corpus
synthétique, fait d'un vocabulaire de 33 mots, est un pire cas (chaque terme touche presque
toutes les portions) ; à remesurer sur un vrai corpus, et à confier au fil du RAG (lot 3) si
l'écart se confirme : borner les candidats du plein texte avant le flou, ou paralléliser les
trois niveaux. Le remplissage de l'index (100 000 portions, sans embedding) a pris 23 min. La RAM est dominée par l'import des
bibliothèques dans chacun des trois processus (environ 110 Mo chacun) : c'est le premier
levier si le Pi dépasse son budget.

## Traçabilité (ET-QUA-06)

`uv run python evals/tracabilite.py` génère la matrice EF → ET → tests depuis
`docs/exigences/exigences.yaml` ; la CI la publie en artefact. Au lot 1, **45 exigences DOIT
sur 48** ont un test ou un scénario documenté ; `tests/recette/test_tracabilite.py` échoue si
un nouvel écart apparaît ou si un écart fermé reste listé.

Scénarios de recette documentés :

- Scénario EF-VER-01 : à chaque modification, la CI clone le dépôt sur une machine vierge,
  installe par `uv sync --locked` et lance les tests et la ligne de commande ; le workflow
  Multiplateforme fait de même sur Windows, macOS et Linux arm64. Aucun chemin absolu ni
  fichier hors dépôt n'est nécessaire.

Écarts restants au lot 1 :

| Exigence | Écart | Suite |
| --- | --- | --- |
| EF-VER-07 | Relier le dépôt d'état à un dépôt GitHub privé depuis l'interface et choisir la fréquence de synchronisation : non fait (la configuration `depot_etat.distant` existe, ni la synchronisation ni l'envoi LFS). | **Fermé** au lot 5 (ADR 0041) : section « Dépôt distant » de la page Sauvegardes, envoi LFS, miroir chiffré, fréquence d'envoi. |
| EF-PLT-02 | Signaler et désactiver proprement un outil indisponible sur la plateforme : aucun outil dépendant de la plateforme n'existe encore. | **Fermé** au lot 7 : le catalogue de l'étape 4.5 marque l'outil « non pris en charge », ne le propose pas au modèle et `estran outils lister` le signale (test `test_ef_plt_02_…`). |
| EF-ACC-06 | Alternative textuelle des graphiques : l'interface du lot 1 n'a pas de graphique. | **Fermé** au lot 5 (ADR 0034) : description et tableau des données de chaque graphique ECharts. |

Couverture partielle à garder en tête : EF-SAV-05 (restauration complète testée, mais
seulement en ligne de commande). EF-ROUT-08 (forcer un niveau ou un modèle par carte, projet
ou agent) est tenue par le routeur de l'étape 4.4, fusionné le 9 décembre.

## Ce qui demande le matériel ou les comptes du propriétaire

- **Raspberry Pi 5** : relancer `evals/performance/mesurer.py` pour les cibles Pi ; tests sur
  Raspberry Pi OS 64 bits (EF-PLT-01) ; démarrage automatique en service système ; sobriété
  sous 1 Go pour 2 agents (EF-QUA-02).
- **Endurance de 72 h** (critère 13.2) : un agent avec un vrai modèle, au moins une
  compaction, un crash provoqué et une reprise sans action en double. Banc dédié, Pi inclus.
- **Clé d'un fournisseur de modèles** : scénario de bout en bout avec un vrai modèle (la
  recette utilise un modèle simulé et rejoué).
- **Lecteurs d'écran** (NVDA, VoiceOver, Orca) : contrôle manuel d'EF-ACC-03 ; axe-core ne
  couvre que la part automatisable du RGAA.
- **Police Luciole** : déposer les fichiers TTF dans `src/estran/themes/polices/luciole/`
  (site inaccessible depuis le conteneur de développement).
- **Embedding** : `estran rag modele telecharger` puis
  `evals/performance/mesurer.py --seulement embedding --racine <dossier>` sur une machine
  qui atteint Hugging Face.

## Reproduire

```sh
uv run pytest tests/recette                       # pannes et traçabilité
uv run python evals/tracabilite.py --lot 1        # matrice du lot 1
uv run python evals/performance/mesurer.py        # mesures 13.3 (100 000 portions)
cd ui && pnpm build && pnpm test:e2e              # interface, accessibilité, recette
```
