# ADR 0030 : compétences

- Statut : proposée
- Date : 2026-12-09

## Contexte

Les spécifications fonctionnelles (6.3, EF-CMPT-01 à 04) demandent des compétences : des
procédures réutilisables en Markdown (nom, description d'usage, étapes, règles, exemples),
dont seules les descriptions sont en permanence dans le contexte, chargées en entier à la
demande, proposées par le curateur mais actives seulement après l'accord du propriétaire,
versionnées et partageables entre agents. L'annuaire des agents liste leurs compétences
publiées (EF-AGT-06, lot 6) et la compaction ne doit jamais toucher les compétences
chargées (EF-CMP-07). Depuis l'ADR 0016, le curateur envoie déjà ses propositions de
compétence dans la file de validation, sans magasin pour les recevoir.

## Décision

1. **Format** (`estran.core.competences`) : un fichier Markdown avec un en-tête YAML
   (`nom`, `description` d'au plus 300 caractères) et les sections Étapes, Règles et
   Exemples, reconnues sans accents ni casse (singulier accepté). Le nom est normalisé en
   minuscules et tirets. Le contenu enregistré est le fichier réécrit sous une forme
   canonique (en-tête régénéré, fins de ligne LF) : relire donne les mêmes octets.
   `lire_proposition` lit avec tolérance un texte du curateur (nom tiré du premier titre,
   description de la justification), mais exige toujours les trois sections.
2. **Magasin partagé** : contrat `Competences` 0.1.0 et `CompetencesSQLite` (point d'entrée
   `competences.sqlite`) dans `commun.db` (migration commune `0006`, `version_schema`
   commun = 6), parce qu'une compétence doit pouvoir passer d'un agent à l'autre
   (EF-CMPT-04) alors que `agent.db` est privée (EF-MEM-08). Une ligne par version ;
   enregistrer un nom existant crée la version suivante et marque la précédente
   « remplacée » avec un lien ; un contenu identique ne crée rien. Transactions
   `BEGIN IMMEDIATE` : deux agents ne prennent pas le même numéro de version.
3. **Visibilité** : une compétence appartient à un agent (`agent`) ou au propriétaire
   (`agent` vide, visible de tous). `partagee` la rend visible de tous les agents ; c'est la
   « compétence publiée » de l'annuaire (le lot 6 lira `lister(..)` et `resumer(..)`). Un
   agent ne peut pas réécrire la compétence d'un autre ; le propriétaire peut, sans en
   changer l'auteur. Retirer la sort des boucles sans l'effacer.
4. **Seul le magasin rend une compétence active** (EF-CMPT-03) : une proposition du
   curateur reste dans la file de validation de l'agent (motif `competence`, contenu déjà
   normalisé quand il est valide) ; l'accepter l'enregistre (origine `curateur`, sources :
   demande, boucle, projet), éventuellement remplacée par le Markdown corrigé du
   propriétaire ; la refuser ne laisse rien. Une proposition identique à la version en
   service n'est pas reproposée. Pas de table « proposition » : la file existe déjà.
5. **Préfixe stable** (EF-CMPT-02) : `CatalogueCompetences` produit un bloc
   `<competences>` (descriptions seules, triées par nom, dans un budget de tokens,
   `competences.budget_descriptions_tokens`, 1 500 par défaut) que la boucle ajoute à son
   message système. Il ne change que si les compétences changent : le cache de prompt est
   préservé. Une erreur du magasin n'empêche pas la boucle (événement `boucle.competences`).
6. **Chargement** : outil `competence` (risque « lecture ») qui rend le Markdown complet
   balisé `<competence nom=… version=…>`. La compaction **épingle** ces résultats :
   micro-compaction, compaction par modèle et troncature de secours ne les retirent ni ne
   les résument jamais (EF-CMP-07, « compétences chargées ») ; la troncature les garde
   juste après le préfixe et le résumé.
7. **Dépôt d'état** : une version par fichier, `commun/competences/<id>.json` ; le champ
   `contenu` y porte le Markdown. Un export lisible en fichiers `.md` se fait par
   `estran competences exporter <dossier>`.
8. **Ligne de commande** `estran competences` : lister, voir, historique, ajouter (depuis un
   fichier Markdown, au propriétaire ou `--pour-agent`, `--partager`), exporter, partager,
   reserver, retirer, reactiver, restaurer (une ancienne version redevient la version
   suivante), propositions, accepter (`--markdown` pour corriger), rejeter. `estran memoire
   accepter` fonctionne aussi pour une compétence.

## Conséquences

- L'agent profite de ses procédures éprouvées sans gonfler son contexte : quelques dizaines
  de tokens par compétence, le reste à la demande.
- Le dépôt d'état range des fichiers JSON par version plutôt qu'un `.md` par compétence
  comme l'esquisse la section 5.4 : la restauration réimporte ainsi les lignes telles
  quelles et le manifeste contrôle leurs empreintes. Le Markdown reste lisible dans le JSON
  et exportable à la demande.
- La migration commune est la `0006`, après celles du bus multi-agents (`0004`, ADR 0027)
  et de la planification (`0005`, ADR 0025).
- L'annuaire du lot 6 lit pour l'instant les compétences déclarées dans les profils
  (`config/agents.yaml`) ; y ajouter les compétences partagées du magasin
  (`Competences.lister`, `resumer`) reste à faire.
- Restent aussi : écran des compétences dans le tableau de
  bord (lot 5).
