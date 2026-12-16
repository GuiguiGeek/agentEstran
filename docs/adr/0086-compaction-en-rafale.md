# ADR 0086 : compaction en rafale, doubles lectures et requête de compaction bornée

- Statut : proposée
- Date : 2026-12-15
- Demande : Guillaume, 15 décembre (issues #133 et #120)
- Complète : ADR 0017 (compaction du contexte)

## Contexte

1. Dès que le contexte dépassait le seuil (60 % de la fenêtre), `Compaction.reduire` retirait
   juste assez pour repasser dessous. Au tour suivant le contexte refranchissait le seuil et
   un ancien message était de nouveau modifié : presque une compaction par tour. Avec
   llama.cpp, toute modification d'un ancien message invalide le cache KV et force le
   recalcul de tout le prompt, ce qui coûte plusieurs dizaines de secondes sur un gros modèle.
2. Les lectures successives d'un même fichier (`lire_fichier`) restaient toutes dans
   l'historique.
3. Un petit modèle local rend parfois un résumé en forme de réplique de chat (« Bien sûr,
   voici… ») au lieu d'un mémo d'avancement.
4. `CompacteurModele.compacter` envoyait tous les éléments candidats en entier au rôle
   « compaction », au moment où le contexte dépasse déjà le seuil : si ce modèle a la même
   fenêtre (ou une plus petite), la requête déborde, échoue, et l'on tombe sur la troncature.

## Décision

1. **Hystérésis** : `compaction.cible_pourcentage` (45 % par défaut). Le seuil déclenche,
   chaque étape (micro, modèle, troncature) vise la cible. L'historique reste ensuite
   identique octet pour octet jusqu'au prochain franchissement du seuil. La cible est ramenée
   au seuil si elle est plus haute ; avec `seuil_tokens`, elle garde le rapport
   cible / seuil (60 → 45 donne 0,75 × `seuil_tokens`).
2. **Doubles lectures** : la micro-compaction remplace, sans modèle, la sortie d'une lecture
   refaite depuis à l'identique (même `chemin`, même `premiere_ligne`, même `nombre_lignes`)
   par `[lecture remplacée par une relecture plus récente de <chemin> [archive:<id>]]`.
   L'ancienne sortie est archivée (outil `rappel`). Une plage différente n'est pas touchée.
   Les arguments en chaîne JSON (llama.cpp) sont lus.
3. **Forme du résumé** : `resume_conversationnel` repère une réplique (formule d'ouverture
   de chat, interpellation, question finale). Le résumé général ou un résumé d'élément de
   cette forme, ou une réponse JSON illisible, est redemandé une fois avec une consigne de
   correction. Au deuxième échec, les résumés fautifs sont écartés (les éléments retirés
   restent archivés et cités par leur référence) et l'événement `compaction.resume_rejete`
   est émis ; une réponse toujours illisible lève comme avant (troncature de secours).
4. **Requête bornée** (issue #120) : chaque message montré au modèle de compaction est réduit
   à `compaction.element_max_caracteres` (1 500 par défaut, début et fin gardés). Les éléments
   sont répartis, des plus anciens aux plus récents, en lots qui tiennent dans la moitié de
   la fenêtre du modèle du rôle « compaction » (la plus petite de sa chaîne de repli, relue
   à chaud par `fenetre_compaction`), au plus `LOTS_MAX` = 4 lots. Les éléments au-delà sont
   gardés. Si un lot échoue après un lot réussi, les décisions déjà prises s'appliquent.

## Conséquences

- Moins de compactions, mais chacune retire davantage ; la troncature de secours vise aussi
  la cible, donc peut archiver plus d'éléments qu'avant (tous retrouvables par `rappel`).
- `cible_pourcentage` égal à `seuil_pourcentage` rend l'ancien comportement.
- Un appel de modèle de plus au pire par lot (relance d'un résumé fautif).
- Nouveaux réglages dans `estran.yaml` et le schéma : `cible_pourcentage`,
  `element_max_caracteres`.
