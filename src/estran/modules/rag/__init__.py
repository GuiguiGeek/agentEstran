"""RAG à trois niveaux : vectoriel, hashtags et plein texte flou (lot 3, EF-RAG).

Ce paquet fournit les briques ; le pipeline qui les enchaîne (indexation et recherche)
arrive avec l'index vectoriel. Briques disponibles :

- découpage par structure et extraction (``decoupage``, ``extraction``) ;
- connecteurs dossier et dépôt Git (``connecteurs``) ;
- index plein texte flou FTS5 + RapidFuzz (``texte``) ;
- étiquetage, normalisation et index des hashtags (``etiquetage``) ;
- analyse de la requête (``requete``) ;
- fusion RRF pondérée et mise en forme balisée (``fusion``).

Tous les index d'un agent partagent un fichier ``rag.db`` (:class:`BaseRag`), reconstructible
à partir des sources (ADR 0007).
"""

from estran.modules.rag.connecteurs import ConnecteurDepotGit, ConnecteurDossier
from estran.modules.rag.decoupage import DecoupeurStructure, type_document_pour
from estran.modules.rag.etiquetage import (
    EtiqueteurModele,
    EtiqueteurRegles,
    IndexHashtags,
    normaliser_hashtag,
)
from estran.modules.rag.fusion import FusionRRF, mettre_en_forme
from estran.modules.rag.requete import AnalyseRequete, analyser_requete
from estran.modules.rag.stockage import BaseRag
from estran.modules.rag.texte import IndexTexteSQLite

__all__ = [
    "AnalyseRequete",
    "BaseRag",
    "ConnecteurDepotGit",
    "ConnecteurDossier",
    "DecoupeurStructure",
    "EtiqueteurModele",
    "EtiqueteurRegles",
    "FusionRRF",
    "IndexHashtags",
    "IndexTexteSQLite",
    "analyser_requete",
    "mettre_en_forme",
    "normaliser_hashtag",
    "type_document_pour",
]
