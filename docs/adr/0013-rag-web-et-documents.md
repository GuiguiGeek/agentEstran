# ADR 0013 : RAG, connecteur web et documents PDF, Office et OpenDocument

- Statut : proposée
- Date : 2026-12-08

## Contexte

Étape 3.6 du lot 3 (EF-RAG-03) et extracteurs restants de l'étape 3.1 (spécifications
techniques 7.1 : « PDF, HTML, Office ; chaque extracteur est un module »). Contraintes : tout
gratuit, léger sur Raspberry Pi, et lecture seule polie envers les sites suivis.

## Décision

1. **PDF par pypdf** (Python pur, aucune bibliothèque système), une section « Page N » par
   page pour que chaque portion dise d'où elle vient. Un PDF chiffré n'est pas indexé.
2. **Office Open XML (docx, pptx, xlsx) et OpenDocument (odt, odp, ods) par la bibliothèque
   standard** (`zipfile` et `xml.etree`) plutôt que python-docx, python-pptx et openpyxl, qui
   tirent lxml et Pillow. Titres, listes et tableaux deviennent du Markdown ; une diapositive
   ou une feuille devient une section. Lignes et cellules vides répétées ignorées (une feuille
   ODS en déclare souvent un million).
3. **Garde-fous** : taille décompressée plafonnée à 50 Mo (bombe ZIP) ; `xml.etree` ne résout
   pas les entités externes et expat 2.6 bloque leur expansion. Fichiers bureautiques admis
   jusqu'à 30 Mo (2 Mo pour le texte).
4. **Connecteur web** : parcours en largeur depuis des pages de départ, limité aux domaines
   (et préfixes) donnés, à une profondeur (2) et à un nombre de pages (200) ; `robots.txt`
   et `nofollow` respectés, délai d'une seconde entre deux requêtes, agent utilisateur
   explicite. Proxy du système respecté (urllib).
5. **Changements** : requêtes conditionnelles (`If-None-Match`, `If-Modified-Since`) puis
   empreinte SHA-256 ; une page qui n'est plus atteinte par un parcours complet est supprimée,
   une page en erreur passagère (5xx, réseau) est gardée ; un parcours coupé par le plafond de
   pages ne supprime rien.
6. **Type de document annoncé par le connecteur** : le pipeline demande d'abord
   `type_document(chemin)` au connecteur (en-tête `Content-Type` pour le web), sinon
   l'extension. Un document devenu illisible est retiré des index.

## Conséquences

- Nouvelle dépendance : `pypdf`. Commande `estran rag indexer --web URL [--profondeur N]
  [--pages-max N]`.
- PDF scannés (images sans texte) : rien à indexer sans OCR, hors périmètre pour l'instant.
- La fréquence de passage (quotidienne pour le web, EF-RAG-03) relève de la planification
  (lot 4) ou du superviseur.
