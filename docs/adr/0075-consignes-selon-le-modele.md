# ADR 0075 : consignes et limites selon le modèle

- Statut : proposée
- Date : 2026-12-11

## Contexte

Guillaume confie des tâches à Estran par des issues GitHub (ADR 0071) et veut les faire
traiter par un modèle local (Qwen 35B-A3B : environ 3 milliards de paramètres actifs). Les
modèles diffèrent beaucoup : un petit modèle a besoin d'être guidé pas à pas, alors que son
temps et ses tokens ne coûtent presque rien. Jusqu'ici, les consignes de l'exécutant étaient
les mêmes pour tous les modèles (ADR 0057), et les limites de la boucle (30 tours, une
relance du livrable, 120 s par appel) aussi.

## Décision

1. **Profil par entrée du registre** (`modeles.yaml`) : `profil: guide | standard |
   autonome`. Absent : `guide` pour un modèle `compatible-openai` (Ollama, llama.cpp, LM
   Studio, vLLM), `standard` sinon. Champ `consignes` : texte ajouté pour ce modèle seul.
2. **Consignes selon le profil**, ajoutées au message système après le routage, pour le
   modèle du niveau de la carte (ou le modèle forcé) :
   - `guide` : méthode en six points (reformuler, planifier, lire avant d'écrire, une
     modification à la fois puis relecture, vérifier après chaque étape, ne rien deviner,
     relire chaque critère) et rappel que le temps ne compte pas ;
   - `standard` : une relecture critère par critère avant de livrer ;
   - `autonome` : rien de plus.
   Le texte change seulement avec le modèle : le préfixe reste stable pour le cache.
3. **Limites selon le profil** : `boucle.profil_guide` (80 tours, 3 relances du livrable par
   défaut) ; un modèle guidé sans `delai_s` déclaré reçoit 600 s par appel.
4. **Compétence livrée « travailler-sur-un-depot »** : procédure pas à pas avec les outils
   git (ADR 0070), ajoutée au magasin au démarrage du superviseur, partagée, seulement si
   elle n'y est pas (une version modifiée par le propriétaire n'est jamais écrasée).
5. **Cartes issues d'une issue GitHub** : la description renvoie à cette compétence et, si le
   modèle de carte n'en donne pas, quatre critères par défaut (demande traitée sans hors
   sujet, tests lancés, demande de fusion « Closes #N », résumé avec le lien).

## Conséquences

- Un modèle local suit une méthode explicite et a le droit de prendre son temps ; un modèle
  distant garde des consignes courtes.
- Le profil se règle dans le formulaire des modèles comme les autres champs.
- Le découpage en sous-cartes reste à l'initiative du modèle (outil `creer_carte`).
- Côté Claude, les issues déléguées sont rédigées sur un gabarit structuré (contexte,
  fichiers, étapes, critères, vérification) : rien à coder.
