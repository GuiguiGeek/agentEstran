# ADR 0016 : mémoire, bible de projet et curateur de fin de boucle

- Statut : proposée
- Date : 2026-12-08

## Contexte

Le lot 2 doit donner à l'agent une mémoire qui survit aux boucles sans gonfler son contexte
(EF-MEM), une bible qui consigne toutes les décisions et actions d'un projet (EF-BIB) et un
curateur qui range, en fin de boucle, ce qui mérite d'être gardé (EF-CUR). Contraintes : la
mémoire d'un agent n'est lisible que par lui (EF-MEM-08), une contradiction ne doit jamais
écraser l'existant (EF-MEM-05, EF-BIB-04), un échec du curateur ne doit pas bloquer la
boucle suivante (EF-CUR-06), tout doit tourner sur un Raspberry Pi et rester gratuit. Le noyau
ne dépend que des contrats (ET-ARC-01). Les contrats `Memoire` 0.1.0, `Bible` 0.1.0 et
`Curateur` 0.1.0 du lot 0 n'avaient aucune implémentation.

## Décision

1. **Contrats** : `Memoire` 0.2.0 et `Bible` 0.2.0 typés (modèles `Souvenir`,
   `SouvenirTrouve`, `EntreeBible`), `Curateur` 0.2.0 (reçoit les entrées voisines, rend des
   `ElementCuration`) et un nouveau contrat `JournalCuration` 0.1.0 : file de validation
   humaine, deltas différés, trace des écritures du curateur. Passage en 0.2.0 sans
   compatibilité : aucune implémentation n'existait.
2. **Stockage dans `agent.db`** (migration `0004`, `version_schema` agent = 4) : tables
   `souvenir`, `entree_bible`, `demande_validation`, `delta_curation`, `ecriture_curation`.
   Une base par agent suffit à garantir EF-MEM-08. Implémentations `memoire.sqlite`,
   `bible.sqlite`, `curation.sqlite` dans `estran.modules.memoire`. Les tables passent par
   l'export Git de l'étape 1.7 : `bible/<mois>.jsonl`, `memoire/souvenirs.jsonl` et
   `memoire/curation/<table>.jsonl` dans le dossier de l'agent.
3. **Étages** : projet, transprojet (sans projet, visible de tous les projets de l'agent) et
   archive (alimentée par la compaction, lot 2 suite). Le contexte de travail reste dans la
   boucle. Statuts : actif, à valider, remplacé, fusionné, annulé ; rien n'est réécrit sans
   trace, seule la suppression demandée par le propriétaire efface (EF-MEM-07).
4. **Recherche** : plein texte flou en Python (termes normalisés sans accents, inclusion,
   distance d'édition RapidFuzz) et, si l'embedding local du RAG est téléchargé, similarité
   cosinus sur un vecteur float32 rangé avec l'identifiant de son modèle. Combinaison 40 %
   texte, 60 % sens. Les vecteurs vivent dans `memoire_index.db`, à côté d'`agent.db` : un
   index reconstructible, hors du dépôt d'état (l'export refuse les colonnes binaires et le
   scanner de secrets bloquerait du base64). `revectoriser()` le reconstruit après une
   restauration ou un changement de modèle. Pas de table `vec0` : la mémoire compte quelques
   milliers d'entrées par agent, un calcul numpy sur les candidats filtrés suffit. Au-delà de
   ~50 000 entrées, passer à l'index vectoriel du RAG derrière le même contrat.
5. **Injection** (`estran.core.memoire.InjecteurContexte`, crochet `contexte_projet` de la
   boucle) : décisions actives liées à la carte (puis les plus récentes), puis souvenirs
   projet et transprojet par priorité = pertinence × (0,5 + 0,5 × confiance) × 0,5^(âge /
   demi-vie) × bonus d'usage, dans un budget de tokens (`memoire.budget_injection_tokens`,
   2 000 par défaut, estimation à 3,5 caractères par token en attendant le comptage par
   tokenizer de l'étape 2.1). Un souvenir injecté compte comme utilisé ; un souvenir inutilisé
   perd en priorité sans être supprimé (EF-MEM-06). Le bloc projet suit le préfixe stable et
   ne le modifie pas (EF-CMP-07).
6. **Outil `rappel`** (risque « lecture ») : recherche dans tous les étages, archive
   comprise, et dans la bible du projet ; lecture d'une entrée par identifiant, y compris une
   référence `archive:<id>` laissée par la compaction (EF-MEM-03). Le contexte d'un outil
   reçoit désormais `projet`.
7. **Curation** (`estran.core.curation.Curation`, remplace le crochet `curateur` de la boucle
   par `curation`) :
   - les actions à effet externe du delta (risque autre que « lecture », statut final) sont
     consignées dans la bible sans modèle, une seule fois grâce à leur clé d'idempotence ;
   - le modèle du rôle `curateur` (`CurateurModele`) reçoit le delta et les entrées voisines
     (`memoire.voisins_curation`) et rend un tableau JSON lu avec tolérance ;
   - doublon → fusion qui garde les sources ; contradiction ou confiance sous
     `memoire.seuil_confiance` (0,6) → souvenir « à valider » et demande dans la file ;
     compétence → file de validation (le magasin de compétences arrive à l'étape 2.6) ;
     sinon écriture directe ; une trace et un événement par écriture ;
   - une décision de la bible qui contredit une décision active la **remplace** directement
     (EF-BIB-04) : elle a été prise pendant la boucle, la bible la consigne et garde
     l'ancienne ; sous le seuil de confiance, elle passe d'abord par la file ;
   - un échec avant toute écriture garde le delta (`delta_curation`) ; chaque curation
     suivante retente d'abord jusqu'à `memoire.reprises_par_curation` deltas. La boucle ne
     voit jamais l'exception.
8. **Décisions du propriétaire** : accepter une demande active l'entrée et marque
   « remplacées » celles qu'elle contredit ; refuser l'annule. Annuler une écriture du
   curateur (EF-CUR-05) annule le souvenir (et réactive les entrées qu'une fusion avait
   absorbées) ou l'entrée de bible. Commandes `estran memoire …` et `estran bible …` en
   attendant le tableau de bord (lot 5), qui appellera les mêmes classes.

## Conséquences

- La boucle démarre avec ce que l'agent sait déjà du projet et du propriétaire, dans un
  budget borné, et peut chercher le reste avec `rappel`.
- Les écritures d'une curation ne sont pas dans une seule transaction (trois magasins) : un
  crash au milieu laisse des écritures partielles, mais chacune est tracée et annulable, et le
  delta n'est différé que si rien n'a encore été écrit.
- Annuler une décision qui en remplaçait une autre ne réactive pas l'ancienne : le
  propriétaire la reconsigne s'il le souhaite (`estran bible decider`).
- La bible n'est pas encore indexée dans le RAG (EF-BIB-05, seconde moitié) : l'export
  Markdown est prêt, l'indexation viendra avec le connecteur interne du RAG.
- Restent pour le lot 2 : comptage de tokens et compaction (2.1, 2.2, ADR 0017), compétences
  (2.6), mesure de perte (2.7).
