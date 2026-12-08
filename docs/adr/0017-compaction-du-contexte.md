# ADR 0017 : compaction du contexte de travail

- Statut : proposée
- Date : 2026-12-08

## Contexte

Estran doit tourner sans arrêt : une boucle longue finit par remplir la fenêtre du modèle.
Les spécifications (EF-CMP-01 à 10, technique 6.3) demandent de mesurer le contexte avec le
tokenizer du modèle actif, de compacter au-delà d'un seuil paramétrable (60 % de la fenêtre
par défaut), d'abord sans modèle puis avec le rôle « compaction », de garder le préfixe stable
pour le cache de prompt, d'archiver tout ce qui est retiré et de prévoir une troncature de
secours. L'étage archive de la mémoire et l'outil `rappel` existent depuis l'ADR 0016.

## Décision

1. **Contrat `Compacteur` 0.2.0** : `micro_compacter(contexte, regles)` et
   `compacter(contexte, regles)` rendent un `ResultatCompaction` (messages, références
   d'archive, nombre d'éléments retirés, modèle). Aucune implémentation n'existait.
2. **Mesure** après chaque tour (`AppelModeles.compter_pour_niveau`) : tokenizer du premier
   modèle du niveau de la carte (`compter_tokens` du fournisseur : API LiteLLM, sinon
   estimation prudente) et sa fenêtre. Seuil = `compaction.seuil_tokens` s'il est donné, sinon
   `compaction.seuil_pourcentage` (60) % de la fenêtre. La section `compaction:` d'`estran.yaml`
   remplace `boucle.seuil_compaction_tokens`.
3. **Préfixe stable** : tout ce qui précède et comprend le bloc carte (consignes, bloc projet,
   bloc carte) n'est jamais envoyé au compacteur ni modifié (EF-CMP-07).
4. **Éléments indivisibles** : un message de l'assistant et les résultats de ses appels
   d'outils, ou un message du propriétaire. Les fournisseurs refusent un appel sans son
   résultat ; on retire ou garde donc l'élément entier.
5. **« Thinkings »** : la boucle n'expose pas encore les blocs de réflexion des fournisseurs ;
   le texte de l'assistant entre deux appels joue ce rôle. Les N derniers
   (`thinkings_conserves`, 10) restent tels quels. Quand les adaptateurs transmettront des
   blocs signés, ils resteront attachés à leur message, que la compaction garde entier.
6. **Trois étapes**, arrêtées dès que le contexte repasse sous le seuil :
   - micro-compaction : résultat d'outil plus ancien que `age_micro_tours` (3) et plus long que
     `taille_micro_tokens` (400) → archivé, remplacé par un extrait et `[archive:<id>]` ;
   - compaction par modèle : éléments numérotés hors `tours_recents` (2) derniers, avec la
     consigne de la carte ; le modèle rend un résumé d'avancement et, par élément, garder,
     résumer ou retirer. Un seul message `<compaction>` porte le résumé (les résumés précédents
     y sont fusionnés), les résumés d'éléments et les références d'archive ;
   - troncature de secours déterministe : préfixe, résumé, puis les éléments les plus récents
     qui tiennent dans le seuil (le dernier toujours), le reste archivé en un objet.
7. **Archive** : chaque élément retiré ou résumé devient un souvenir de l'étage archive du
   projet (sources : compaction, boucle, carte), retrouvé par `rappel` ou par sa référence
   (EF-CMP-08). Si l'archive est indisponible, la troncature se fait quand même et le signale.
8. **Journal** : un événement `compaction.journal` par compaction (tokens avant et après,
   seuil, étapes, éléments retirés, références, modèle) et un span `compaction.reduire`
   (EF-CMP-09). Un échec d'étape émet `compaction.echec` et passe à la suivante ; la boucle
   n'est jamais interrompue par la compaction.
9. **Boucle** : le crochet `compacteur=` devient `compaction=` (objet `Compaction`, méthode
   `reduire(messages, contexte)`) ; le contexte compacté est sauvegardé dans le point de
   reprise suivant comme le reste de l'état.

## Conséquences

- Une boucle peut enchaîner des dizaines de tours sans saturer la fenêtre ; ce qui sort du
  contexte reste consultable.
- Compter avec le tokenizer du modèle coûte un calcul `litellm.token_counter` par tour, qui
  peut charger un tokenizer la première fois selon le modèle ; en cas d'erreur, l'estimation
  prudente prend le relais. Les modèles déclarés `tokenizer: estimation` ne font aucun calcul.
- La mesure de perte après compaction (étape 2.7, `evals/`) reste à écrire : elle comparera
  les réponses d'un jeu de questions avant et après compaction.
