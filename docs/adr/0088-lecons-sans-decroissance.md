# ADR 0088 : leçons opérationnelles sans décroissance

- Statut : proposée
- Date : 2026-12-15
- Demande : issue #136 (analyse comparative, horizon court terme)

## Contexte

L'injection du bloc projet (ADR 0016, point 5) classe les souvenirs par pertinence ×
(0,5 + 0,5 × confiance) × 0,5^(âge / demi-vie) × bonus d'usage. Tous les souvenirs vieillissent
de la même façon. Or une **leçon opérationnelle** (« sur ce dépôt, toujours passer `--no-sync`
à `uv` », une convention d'outil, la correction d'une erreur déjà commise) reste aussi juste
dans six mois qu'aujourd'hui : la laisser décroître, c'est refaire l'erreur qu'elle évitait.

## Décision

1. **Nature d'un souvenir** : nouveau champ `Souvenir.nature`, `fait` (par défaut) ou
   `lecon` (`NatureSouvenir`). Colonne `nature` de la table `souvenir`, migration agent
   `0007` avec la valeur par défaut `fait` : les souvenirs existants ne changent pas
   (`VERSION_SCHEMA_AGENT` = 7). Une étiquette dans `sources` aurait évité la migration, mais
   `sources` décrit l'origine d'une entrée et se concatène à la fusion : la nature y serait
   ambiguë et impossible à filtrer en SQL.
2. **Pas de décroissance pour une leçon** : dans `priorite()`, le facteur d'âge vaut 1 pour
   une leçon. La pertinence, la confiance et le bonus d'usage comptent toujours ; une leçon
   remplacée, fusionnée, annulée ou à valider n'est pas injectée, comme tout souvenir.
3. **Plafond** : les leçons occupent au plus `memoire.part_lecons_max` du budget d'injection
   (0,4 par défaut, soit 800 tokens sur 2 000). Sans lui, des leçons qui ne vieillissent
   jamais finiraient par remplir tout le bloc et chasser les faits récents. 0 n'injecte
   aucune leçon (elles restent accessibles par `rappel`), 1 retire le plafond.
4. **Fusion** : un doublon qui réunit une leçon et un fait donne une leçon, pour ne pas perdre
   la correction.
5. **Curateur** : chaque élément peut porter `"nature": "lecon"` pour les destinations
   `projet` et `transprojet` ; une valeur absente ou inconnue vaut `fait`. Les voisins
   montrés au curateur disent leur nature.
6. **Contrat `Memoire` 0.3.0** (compatible) : `lister(..., nature=)` filtre par nature, et
   `modifier` accepte `nature` pour qu'on reclasse une entrée.
7. **Visibilité** : `estran memoire lister --nature lecon`, `ajouter --nature lecon`,
   `modifier --nature` ; l'API `GET /api/agents/{agent}/memoire?nature=lecon` ; la page
   « Connaissances » ajoute « leçon » à l'étage ; le bloc injecté et l'outil `rappel`
   marquent les leçons (« projet, leçon »). L'événement `memoire.injection` compte les leçons.

## Conséquences

- Une leçon ancienne garde sa place face à un fait de même pertinence soumis à la demi-vie
  (`tests/memoire/test_lecons.py`).
- Une leçon fausse ne s'efface plus d'elle-même avec le temps : il faut la contredire (le
  curateur la remplace, ou elle part en file de validation) ou la reclasser à la main. C'est
  le prix d'une mémoire qui n'oublie pas ses corrections ; le plafond en borne l'effet.
- Les exports du dépôt d'état gagnent la colonne `nature` ; un export antérieur se restaure
  puis migre en `0007`, ses souvenirs deviennent des faits.
