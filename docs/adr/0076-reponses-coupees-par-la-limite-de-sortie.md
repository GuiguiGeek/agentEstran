# ADR 0076 : réponses coupées par la limite de sortie

- Statut : proposée
- Date : 2026-12-11

## Contexte

Essai sous Windows avec Qwen 35B-A3B servi par llama-server (`--jinja`, contexte 262144).
Une carte demandait un fichier HTML complet « en une seule fois ». Trois défauts se sont
enchaînés jusqu'à l'échec de la carte après trois tentatives :

1. **Plafond de sortie.** Estran envoie `max_tokens = min(sortie_max, 16000)`. L'entrée
   locale du registre avait `sortie_max: 8192` (valeur de l'exemple) : chaque réponse
   s'arrêtait pile à 8192 tokens, au milieu de l'appel `ecrire_fichier`. La fin `length` était
   ignorée : l'appel incomplet partait à l'exécution, et la carte recommençait tout.
2. **Historique refusé par llama.cpp.** Les arguments d'un appel coupé ne sont pas du JSON
   valide ; Estran les gardait en texte et les renvoyait encodés comme une chaîne JSON. Le
   gabarit Jinja de Qwen exige un objet : erreur 500 « Unexpected argument types. Expected
   dict », trois réessais, puis repli.
3. **Repli Gemini refusé.** LiteLLM décode la même chaîne pour en faire
   `functionCall.args`, que Gemini veut sous forme d'objet : `BadRequestError`. Le motif de la
   carte n'en montrait que la première ligne (« GeminiException BadRequestError - { »).

## Décision

1. **Sortie demandée.** Un serveur local (`compatible-openai`) reçoit `sortie_max` tel quel ;
   le plafond de 16000 ne vaut plus que pour les fournisseurs distants (délais HTTP). Le
   délai d'appel (`parametres.delai_s`, 600 s pour un modèle guidé) reste le garde-fou.
   L'assistant de modèles locaux propose `min(16384, fenetre / 4)` au lieu de 4096.
2. **Troncature détectée.** `ReponseModele.tronquee` vaut vrai quand la fin de génération
   est `length` (ou `max_tokens`).
3. **Suite plutôt que recommencer.** Dans la boucle, sur une réponse coupée :
   - un **appel d'outil coupé** (le dernier appel d'une réponse tronquée, et tout appel dont
     les arguments ne sont pas un objet) n'est **ni exécuté ni renvoyé** au modèle ; les
     appels complets qui le précèdent sont exécutés ; le modèle reçoit un message qui lui
     demande d'écrire le fichier en plusieurs appels (`ecrire_fichier`, puis mode
     « ajouter ») ;
   - un **texte coupé** est gardé dans l'historique et le modèle reçoit « continue exactement
     là où tu t'es arrêté » ; les morceaux sont recollés devant la réponse finale, qui devient
     le livrable ; si le modèle passe aux outils entre-temps, les morceaux sont oubliés ;
   - au plus `boucle.continuations_max` suites (6 par défaut, 0 désactive) ; au-delà, la
     réponse est prise telle quelle, comme avant.
   Les consignes guidées (ADR 0075) recommandent d'écrire un gros fichier en plusieurs appels.
4. **Morceau envoyé en mode « remplacer ».** Cas réel suivant : le modèle a écrit le fichier
   en plusieurs appels, puis envoyé le dernier morceau sans `mode: ajouter`, ce qui aurait
   effacé le début. La boucle retient la taille écrite par `ecrire_fichier` dans chaque
   fichier ; un « remplacer » sur un fichier déjà écrit dans la boucle, avec un contenu de
   moins de la moitié de cette taille, est refusé avant toute demande d'approbation, avec
   un message qui dit d'utiliser « ajouter » ou d'envoyer le fichier complet. Une réécriture
   complète reste permise. La description de l'outil rappelle le mode « ajouter ».
5. **Arguments toujours sous forme d'objet.** À l'envoi, des arguments illisibles deviennent
   `{"arguments_illisibles": "<texte borné à 2000 caractères>"}`, vide → `{}` : l'historique
   est accepté par le gabarit de Qwen comme par Gemini, même pour un état sauvegardé avant
   ce correctif.
6. **Erreurs lisibles.** Le détail d'une erreur du fournisseur reprend le champ `message` du
   corps JSON, sur une ligne, borné à 600 caractères.

## Conséquences

- Un livrable long sort en plusieurs réponses au lieu d'échouer ; le coût est d'un tour par
  suite, négligeable en local.
- Un serveur local mal réglé (fenêtre trop petite pour `sortie_max`) répond par une erreur
  de contexte au lieu d'une réponse courte : régler `sortie_max` sous la taille de contexte
  du serveur (`-c` de llama.cpp, `num_ctx` d'Ollama).
- Nouvel événement `boucle.suite_demandee` et `modeles.sortie_tronquee` dans les journaux.
- Le contrat `FournisseurModele` gagne un champ facultatif : compatible.
