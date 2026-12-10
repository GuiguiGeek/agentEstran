# ADR 0047 : e-mail, surveillance des sources et réindexation du RAG

- Statut : proposée
- Date : 2026-12-10

## Contexte

Le plan réserve au lot 7 le connecteur e-mail du RAG (EF-RAG-02). La recette étendue à tous
les lots (ADR 0046) a montré cinq autres manques du lot 3 : les sources n'étaient réindexées
qu'à la main (EF-RAG-03), rien ne demandait au modèle de citer ses sources (EF-RAG-09), une
source ne pouvait pas être retirée (EF-RAG-10), le tableau de bord ne permettait pas de tester
une requête (EF-RAG-12) et un changement de modèle d'embedding n'était pas pris en charge
(EF-RAG-13) : le nouvel index vide servait aussitôt les recherches.

## Décision

1. **IMAP en lecture seule, bibliothèque standard** (`imaplib`, aucune dépendance) :
   `EXAMINE` et `BODY.PEEK[]` seulement, jamais `STORE`, `COPY`, `MOVE`, `APPEND` ni
   `EXPUNGE`. TLS direct (`imaps://`, 993) ou STARTTLS (`imap://`), jamais en clair. Un
   message devient le document `<boîte>/<uidvalidity>-<uid>.eml`, converti en Markdown
   (objet, expéditeur, date, texte, pièces jointes nommées mais non extraites). Fenêtre de
   365 jours par défaut. Le mot de passe est un secret du coffre (ADR 0041), nommé dans la
   source. POP3 et Microsoft Graph ne sont pas pris en charge.
2. **Sources déclarées = sources surveillées** : `config/sources.yaml` (ADR 0042) accepte le
   type `email` et `intervalle_minutes`. Une tâche de fond du processus d'agent
   (`SurveillanceSources`) relit le fichier chaque minute et réindexe ce qui est dû :
   dossiers et dépôts toutes les 5 minutes, e-mail toutes les 60, web toutes les 1 440. La
   détection reste par empreintes, sans service de surveillance du système : portable, et
   un passage sans changement ne coûte que des `stat`. Une source en erreur est retentée au
   passage suivant sans rien bloquer.
3. **Changement de modèle d'embedding** : le nouvel index se construit à côté
   (`MoteurRag.revectoriser`, reprenable, par lots), lancé par la surveillance. Jusqu'à la
   bascule atomique, le niveau vectoriel interroge l'ancien index si le modèle précédent est
   fourni ; sinon il se tait et les niveaux hashtags et plein texte, qui ne dépendent pas du
   modèle, continuent de servir.
4. **Citations** : l'attribut d'un extrait devient `indexe_le` ; l'outil
   `chercher_documents` précède ses extraits d'une consigne de citation (document,
   emplacement, date d'indexation).
5. **Retrait** : `estran rag retirer <source>` supprime toutes les portions de la source,
   dans les trois index, puis sa déclaration ; `estran rag sources` liste les sources
   déclarées et indexées.
6. **Requête d'essai** : `POST /api/rag/essai` et un formulaire dans la vue RAG montrent les
   résultats, les niveaux qui ont trouvé chacun et la contribution totale de chaque niveau.

## Conséquences

- Le recensement des accès réseau (EF-QUA-04) inclut `modules/rag/connecteurs_email.py`.
- Un seul compte IMAP par source ; plusieurs boîtes du même compte sont possibles
  (`boites`).
- Pendant une reconstruction sans le modèle précédent, la qualité de recherche baisse
  (pas de vectoriel) mais ne s'arrête pas. Le cas réel, avec le modèle du catalogue, reste à
  mesurer sur le Pi 5 avec le reste de l'étape 3.7.
