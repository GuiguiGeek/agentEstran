"""Embedding ONNX sur CPU : téléchargement vérifié, lots, préfixes, regroupement (étape 3.2)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from estran.interfaces import Embedder, ErreurConfiguration, ErreurPermanente, ErreurTemporaire
from estran.modules.rag.embedding import (
    E5_SMALL_INT8,
    CatalogueModele,
    EmbedderONNX,
    EmbedderReseau,
    FichierModele,
    _session_onnx,
    modele_present,
    regroupement_moyen,
    telecharger_modele,
)

MODELE = b"faux modele onnx"
TOKENIZER = b'{"faux": "tokenizer"}'


def catalogue(sha_modele: str | None = None) -> CatalogueModele:
    return CatalogueModele(
        nom="faux",
        depot="test/faux",
        revision="0123456789abcdef0123",
        modele=FichierModele(
            "onnx/model.onnx", sha_modele or hashlib.sha256(MODELE).hexdigest(), len(MODELE)
        ),
        tokenizer=FichierModele(
            "tokenizer.json", hashlib.sha256(TOKENIZER).hexdigest(), len(TOKENIZER)
        ),
        dimension=3,
        prefixe_passage="passage: ",
        prefixe_requete="query: ",
    )


def ouvrir(urls: list[str]) -> Any:
    def faire(url: str) -> io.BytesIO:
        urls.append(url)
        return io.BytesIO(MODELE if url.endswith(".onnx") else TOKENIZER)

    return faire


def test_telechargement_verifie_et_idempotent(tmp_path: Path) -> None:
    urls: list[str] = []
    cat = catalogue()
    telecharger_modele(cat, tmp_path, ouvrir(urls))
    assert urls == [
        "https://huggingface.co/test/faux/resolve/0123456789abcdef0123/onnx/model.onnx",
        "https://huggingface.co/test/faux/resolve/0123456789abcdef0123/tokenizer.json",
    ]
    assert (tmp_path / "model.onnx").read_bytes() == MODELE
    assert modele_present(cat, tmp_path)
    telecharger_modele(cat, tmp_path, ouvrir(urls))
    assert len(urls) == 2  # rien à retélécharger


def test_empreinte_inattendue_refusee(tmp_path: Path) -> None:
    with pytest.raises(ErreurPermanente, match="Empreinte inattendue"):
        telecharger_modele(catalogue("0" * 64), tmp_path, ouvrir([]))
    assert list(tmp_path.iterdir()) == []


def test_panne_reseau(tmp_path: Path) -> None:
    def panne(url: str) -> Any:
        raise OSError("réseau coupé")

    with pytest.raises(ErreurTemporaire):
        telecharger_modele(catalogue(), tmp_path, panne)


def test_catalogue_par_defaut_fige() -> None:
    assert E5_SMALL_INT8.dimension == 384
    assert E5_SMALL_INT8.identifiant == "multilingual-e5-small-int8@761b726dd34f"
    assert len(E5_SMALL_INT8.modele.sha256) == 64 and len(E5_SMALL_INT8.revision) == 40


def test_ef_rag_05_modele_local_multilingue_sur_cpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EF-RAG-05 : modèle d'embedding local, multilingue (dont le français), exécuté sur CPU."""
    assert "multilingual" in E5_SMALL_INT8.nom
    ort = pytest.importorskip("onnxruntime")
    demandes: list[Any] = []

    def session(chemin: str, sess_options: Any = None, providers: Any = None) -> object:
        demandes.append(providers)
        return object()

    monkeypatch.setattr(ort, "InferenceSession", session)
    _session_onnx(tmp_path / "model.onnx", 2)
    assert demandes == [["CPUExecutionProvider"]]


def test_regroupement_moyen_ignore_le_remplissage() -> None:
    etats = np.array([[[1.0, 0, 0], [0, 1.0, 0], [9, 9, 9]]], dtype=np.float32)
    masque = np.array([[1, 1, 0]])
    vecteur = regroupement_moyen(etats, masque)[0]
    assert np.allclose(vecteur, [2**-0.5, 2**-0.5, 0])


@dataclass
class Encodage:
    ids: list[int]
    attention_mask: list[int]


class FauxTokenizer:
    def __init__(self) -> None:
        self.lots: list[list[str]] = []

    def encode_batch(self, textes: list[str]) -> list[Encodage]:
        self.lots.append(textes)
        longueur = max(len(t) for t in textes)
        return [
            Encodage([ord(c) for c in t] + [0] * (longueur - len(t)),
                     [1] * len(t) + [0] * (longueur - len(t)))
            for t in textes
        ]  # fmt: skip


@dataclass
class Entree:
    name: str


class FausseSession:
    def __init__(self) -> None:
        self.entrees: list[dict[str, Any]] = []

    def get_inputs(self) -> list[Entree]:
        return [Entree("input_ids"), Entree("attention_mask"), Entree("token_type_ids")]

    def run(self, sorties: Any, entrees: dict[str, Any]) -> list[Any]:
        self.entrees.append(entrees)
        ids = entrees["input_ids"].astype(np.float32)
        # État caché : (longueur, code du caractère, 1) pour chaque token.
        return [np.stack([np.ones_like(ids), ids, np.ones_like(ids) * 2], axis=-1)]


def embedder(tmp_path: Path, **options: Any) -> tuple[EmbedderONNX, FauxTokenizer, FausseSession]:
    cat = catalogue()
    telecharger_modele(cat, tmp_path, ouvrir([]))
    tok, session = FauxTokenizer(), FausseSession()
    fils: list[int] = []

    def fabrique_session(chemin: Path, n: int) -> FausseSession:
        assert chemin.name == "model.onnx"
        fils.append(n)
        return session

    e = EmbedderONNX(
        tmp_path, cat, fabrique_session=fabrique_session,
        fabrique_tokenizer=lambda chemin, longueur: tok, **options,
    )  # fmt: skip
    return e, tok, session


def test_embedder_lots_prefixes_et_ordre(tmp_path: Path) -> None:
    e, tok, session = embedder(tmp_path, taille_lot=2)
    assert isinstance(e, Embedder)
    textes = ["ccc", "a", "bb"]
    vecteurs = asyncio.run(e.vectoriser(textes))
    assert len(vecteurs) == 3 and all(len(v) == 3 for v in vecteurs)
    assert all(abs(np.linalg.norm(v) - 1) < 1e-5 for v in vecteurs)
    # Triés par longueur, puis rendus dans l'ordre d'origine.
    assert tok.lots == [["passage: a", "passage: bb"], ["passage: ccc"]]
    assert "token_type_ids" in session.entrees[0]
    seul = asyncio.run(e.vectoriser(["ccc"]))[0]
    assert np.allclose(seul, vecteurs[0], atol=1e-6)
    asyncio.run(e.vectoriser(["x"], requete=True))
    assert tok.lots[-1] == ["query: x"]
    assert asyncio.run(e.vectoriser([])) == []
    assert e.identifiant_modele == "faux@0123456789ab" and e.dimension == 3


def test_fils_plafonnes(tmp_path: Path) -> None:
    e, *_ = embedder(tmp_path, fils=10_000)
    assert e.fils == (os.cpu_count() or 1)


def test_session_sans_arene_sur_le_pi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue #121 : l'arène mémoire d'ONNX Runtime est coupée sur un Raspberry Pi."""
    ort = pytest.importorskip("onnxruntime")
    from estran.modules.rag import embedding as mod

    options_vues: list[Any] = []

    def session(chemin: str, sess_options: Any = None, providers: Any = None) -> object:
        options_vues.append(sess_options)
        return object()

    monkeypatch.setattr(ort, "InferenceSession", session)
    for pi in (True, False):
        monkeypatch.setattr(mod, "_sur_raspberry_pi", lambda pi=pi: pi)
        _session_onnx(tmp_path / "model.onnx", 2)
    assert [o.enable_cpu_mem_arena for o in options_vues] == [False, True]


def test_embedder_libere_apres_inactivite(tmp_path: Path) -> None:
    """Issue #121 : l'API libère le modèle après ``liberer_apres_s`` sans usage."""
    e, *_ = embedder(tmp_path, liberer_apres_s=0.05)
    e.vectoriser_sync(["a"])
    assert e.charge
    time.sleep(0.03)
    e.vectoriser_sync(["b"])  # l'usage repousse la libération
    time.sleep(0.03)
    assert e.charge
    for _ in range(100):
        if not e.charge:
            break
        time.sleep(0.01)
    assert not e.charge
    assert len(e.vectoriser_sync(["c"])[0]) == 3  # rechargé au besoin
    e.decharger()


def test_un_seul_embedder_par_processus(tmp_path: Path) -> None:
    from estran.modules.rag.embedding import embedder_onnx_partage

    premier = embedder_onnx_partage(tmp_path, liberer_apres_s=60)
    assert embedder_onnx_partage(tmp_path / ".") is premier
    assert premier.liberer_apres_s == 60
    assert embedder_onnx_partage(tmp_path, catalogue()) is not premier


def test_modele_absent(tmp_path: Path) -> None:
    with pytest.raises(ErreurConfiguration, match="telecharger"):
        EmbedderONNX(tmp_path, catalogue()).vectoriser_sync(["x"])


def test_embedder_reseau(monkeypatch: pytest.MonkeyPatch) -> None:
    import litellm

    appels: list[dict[str, Any]] = []

    class Reponse:
        def __init__(self, n: int) -> None:
            self.data = [{"embedding": [3.0, 4.0]} for _ in range(n)]

    async def faux(**options: Any) -> Reponse:
        appels.append(options)
        return Reponse(len(options["input"]))

    monkeypatch.setattr(litellm, "aembedding", faux)
    e = EmbedderReseau("ollama/nomic", 2, adresse="http://gpu:11434", prefixe_requete="q: ")
    assert isinstance(e, Embedder)
    assert asyncio.run(e.vectoriser(["a"], requete=True)) == [pytest.approx([0.6, 0.8])]
    assert appels[0]["input"] == ["q: a"] and appels[0]["api_base"] == "http://gpu:11434"
    mauvais = EmbedderReseau("ollama/nomic", 3)
    with pytest.raises(ErreurPermanente):
        asyncio.run(mauvais.vectoriser(["a"]))


@pytest.mark.skipif(
    os.environ.get("ESTRAN_TEST_EMBEDDING_REEL") != "1",
    reason="télécharge 135 Mo : ESTRAN_TEST_EMBEDDING_REEL=1 pour l'activer",
)
def test_modele_reel(tmp_path_factory: pytest.TempPathFactory) -> None:
    dossier = Path(os.environ.get("ESTRAN_DOSSIER_MODELES", tmp_path_factory.mktemp("modele")))
    telecharger_modele(E5_SMALL_INT8, dossier)
    e = EmbedderONNX(dossier)
    (q,) = e.vectoriser_sync(["Comment fonctionnent les marées ?"], requete=True)
    docs = e.vectoriser_sync(["Le chat dort sur le canapé.", "La marée monte deux fois par jour."])
    assert len(q) == 384
    assert np.dot(q, docs[1]) > np.dot(q, docs[0])


def test_cli_etat_du_modele(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from estran.cli import main

    assert main(["rag", "modele", "etat", "--racine", str(tmp_path)]) == 1
    assert "absent" in capsys.readouterr().out
