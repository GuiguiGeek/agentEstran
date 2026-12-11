# ADR 0057 : livrable visible et boucle qui aboutit avec un petit modèle

- Statut : proposée
- Date : 2026-12-10

## Contexte

Premier essai réel sous Windows avec un modèle local (Qwen3.6-35B-A3B servi par llama.cpp,
entrée `local-leger`). Carte « test 01 » : « Écris un haïku sur l'estran et donne-moi le
nombre de syllabes de chaque vers ». Parcours observé :

1. au niveau standard, le modèle a mis le haïku dans `notifier_proprietaire` puis a conclu
   par une simple annonce de fin ; le validateur, qui ne voit que la réponse finale, a refusé
   à raison, et la carte est montée au niveau expert (escalade) ;
2. au niveau expert, le modèle a de nouveau appelé `notifier_proprietaire` (annonce de fin) ;
   l'outil est de catégorie « écriture », donc soumis au contrôleur indépendant, qui l'a jugé
   « non conforme » parce que l'action ne contenait ni le haïku ni le comptage. Un avis non
   conforme renvoie au propriétaire : carte « En attente d'approbation ».

Guillaume avait l'impression que l'agent bouclait. Une seconde carte identique (« test 02 »)
a abouti en un tour, mais le haïku n'était visible nulle part dans l'interface : le reçu ne
gardait que les chiffres de la boucle. Exigence de Guillaume : le résultat de chaque carte
doit se lire dans l'interface graphique.

## Décision

1. **Consignes de l'exécutant** : le livrable va en entier dans la réponse finale, sans
   appel d'outil ; une tâche simple se traite sans outil ; `notifier_proprietaire` ne sert
   ni à livrer ni à annoncer la fin (le reçu le fait) ; les appels d'outils passent par le
   mécanisme prévu, pas par du JSON dans le texte. La description de l'outil le répète.
2. **Relance du livrable** : une réponse finale vide, ou de moins de 300 caractères après une
   notification, est relancée une fois (`boucle.relances_livrable_max`, 1 par défaut, 0 la
   désactive) avec une consigne explicite. La relance compte un tour, reste sous `tours_max`
   et produit l'événement `boucle.relance_livrable`. Elle évite une escalade inutile.
3. **Contrôleur indépendant** : un outil peut déclarer `CONTROLE_INDEPENDANT = False`
   (fiche `controle: false`) ; c'est le cas de `notifier_proprietaire`, dont le seul
   destinataire est le propriétaire. Les règles de `politique.yaml` s'appliquent toujours, et
   `outils.<nom>.controle` permet de forcer le contrôle dans un sens ou dans l'autre. La
   consigne du contrôleur précise qu'une action n'est souvent qu'une étape : il juge si elle
   sert la demande et respecte les règles, pas si elle contient le résultat final.
4. **Livrable dans le reçu** : `Recu.resultat` garde la réponse finale (20 000 caractères au
   plus). Pour les reçus antérieurs, l'API relit la dernière réponse sans appel d'outil dans
   les tours journalisés.
5. **Interface** : la carte conclue (Terminé, Bloqué) affiche un extrait du résultat ; le
   reçu, accessible dès qu'une boucle a traité la carte, montre le résultat complet et
   l'historique des tours (réponses, appels d'outils et résultats) dans un bloc dépliable.
   Une carte relancée affiche « tentative N sur M », M valant 1 + `plafond_escalades`.
6. **Petits modèles locaux** : le fournisseur retire le raisonnement `<think>…</think>` resté
   dans le texte et reconnaît les appels écrits `<tool_call>{json}</tool_call>` (format Qwen
   et Hermes) quand le serveur ne les a pas extraits.

## Conséquences

- Une tâche simple aboutit sans approbation ni escalade, même avec un modèle peu discipliné.
- La boucle reste bornée : `tours_max`, coupe-circuits, une relance au plus, plafond
  d'escalades, désormais visible sur la carte.
- La vue kanban lit les reçus des cartes conclues (200 au plus) : une requête par appel.
- Les reçus restent compatibles : champ nouveau, facultatif.
