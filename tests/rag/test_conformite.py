"""ET-CTR-01, ET-PLG-01 : les briques RAG respectent leurs contrats et sont déclarées."""

from __future__ import annotations

import pytest

from estran.core.chargeur import charger, verifier_compatibilite
from estran.interfaces import CONTRATS

MODULES = {
    "rag.decoupeur": "Decoupeur",
    "rag.connecteur.dossier": "Connecteur",
    "rag.connecteur.git": "Connecteur",
    "rag.connecteur.web": "Connecteur",
    "rag.texte.sqlite": "IndexTexte",
    "rag.etiqueteur.modele": "Etiqueteur",
    "rag.etiqueteur.regles": "Etiqueteur",
    "rag.fusion.rrf": "Fusion",
    "rag.embedder.onnx": "Embedder",
    "rag.embedder.reseau": "Embedder",
    "rag.vectoriel.sqlite": "IndexVectoriel",
}


@pytest.mark.parametrize(("nom", "contrat"), sorted(MODULES.items()))
def test_point_d_entree_et_version(nom: str, contrat: str) -> None:
    classe = charger(nom, CONTRATS[contrat])
    verifier_compatibilite(CONTRATS[contrat], classe)
