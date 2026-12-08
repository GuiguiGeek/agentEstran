"""RAG à trois niveaux : vectoriel, hashtags et plein texte flou (lot 3, EF-RAG).

:class:`MoteurRag` (``pipeline``) enchaîne les briques : indexation incrémentale et
recherche. Briques :

- découpage par structure et extraction (``decoupage``, ``extraction``) ;
- connecteurs dossier et dépôt Git (``connecteurs``), web (``web``) ;
- extraction PDF, Office et OpenDocument (``bureautique``) ;
- embedding ONNX sur CPU et index vectoriel sqlite-vec (``embedding``, ``vectoriel``), file
  d'embedding partagée entre agents (``file_embedding``) ;
- index plein texte flou FTS5 + RapidFuzz (``texte``) ;
- étiquetage, normalisation et index des hashtags (``etiquetage``), voisins sémantiques des
  hashtags (``voisins``) ;
- analyse de la requête (``requete``) ;
- fusion RRF pondérée et mise en forme balisée (``fusion``).

Tous les index d'un agent partagent un fichier ``rag.db`` (:class:`BaseRag`), reconstructible
à partir des sources (ADR 0007).
"""

from estran.modules.rag.connecteurs import ConnecteurDepotGit, ConnecteurDossier
from estran.modules.rag.decoupage import DecoupeurStructure, type_document_pour
from estran.modules.rag.embedding import (
    CATALOGUE,
    E5_SMALL_INT8,
    EmbedderONNX,
    EmbedderReseau,
    telecharger_modele,
)
from estran.modules.rag.etiquetage import (
    EtiqueteurModele,
    EtiqueteurRegles,
    IndexHashtags,
    normaliser_hashtag,
)
from estran.modules.rag.file_embedding import FileEmbedding
from estran.modules.rag.fusion import FusionRRF, mettre_en_forme
from estran.modules.rag.pipeline import BilanIndexation, MoteurRag, ResultatRag
from estran.modules.rag.requete import AnalyseRequete, analyser_requete
from estran.modules.rag.stockage import BaseRag
from estran.modules.rag.texte import IndexTexteSQLite
from estran.modules.rag.vectoriel import IndexVectorielSQLite
from estran.modules.rag.voisins import VoisinsHashtags
from estran.modules.rag.web import ConnecteurWeb

__all__ = [
    "CATALOGUE",
    "E5_SMALL_INT8",
    "AnalyseRequete",
    "BaseRag",
    "BilanIndexation",
    "ConnecteurDepotGit",
    "ConnecteurDossier",
    "ConnecteurWeb",
    "DecoupeurStructure",
    "EmbedderONNX",
    "EmbedderReseau",
    "EtiqueteurModele",
    "EtiqueteurRegles",
    "FileEmbedding",
    "FusionRRF",
    "IndexHashtags",
    "IndexTexteSQLite",
    "IndexVectorielSQLite",
    "MoteurRag",
    "ResultatRag",
    "VoisinsHashtags",
    "analyser_requete",
    "mettre_en_forme",
    "normaliser_hashtag",
    "telecharger_modele",
    "type_document_pour",
]
