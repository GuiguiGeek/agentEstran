"""Issue #121 : lecteur séparé de l'écrivain et exécuteur dédié au RAG."""

from __future__ import annotations

import asyncio
import contextvars
import threading
import time
from pathlib import Path

from estran.modules.rag.stockage import BaseRag, en_fil_rag
from estran.modules.rag.vectoriel import IndexVectorielSQLite


def _base(tmp_path: Path) -> BaseRag:
    base = BaseRag(tmp_path / "rag.db")
    base.script("CREATE TABLE IF NOT EXISTS t (v INTEGER)")
    with base.transaction() as c:
        c.execute("INSERT INTO t VALUES (1)")
    return base


def _compter(base: BaseRag) -> int:
    return int(base.lire(lambda c: c.execute("SELECT count(*) FROM t").fetchone()[0]))


def test_lecture_sans_attendre_une_transaction_d_indexation(tmp_path: Path) -> None:
    base = _base(tmp_path)
    ouverte, finir = threading.Event(), threading.Event()
    vus_dans_la_transaction: list[int] = []

    def indexer() -> None:
        with base.transaction() as c:
            c.execute("INSERT INTO t VALUES (2)")
            vus_dans_la_transaction.append(_compter(base))  # voit sa propre écriture
            ouverte.set()
            finir.wait(5)

    fil = threading.Thread(target=indexer)
    fil.start()
    assert ouverte.wait(5)
    debut = time.monotonic()
    assert _compter(base) == 1  # données validées seulement, sans attendre le verrou
    assert time.monotonic() - debut < 1
    finir.set()
    fil.join(5)
    assert vus_dans_la_transaction == [2]
    assert _compter(base) == 2
    base.fermer()


def test_base_en_memoire_garde_une_seule_connexion() -> None:
    base = BaseRag(":memory:")
    base.script("CREATE TABLE t (v INTEGER)")
    with base.transaction() as c:
        c.execute("INSERT INTO t VALUES (1)")
    assert _compter(base) == 1
    base.fermer()


def test_extension_vectorielle_chargee_dans_le_lecteur(tmp_path: Path) -> None:
    base = BaseRag(tmp_path / "rag.db")
    _compter_vide = base.lire(lambda c: c.execute("SELECT 1").fetchone()[0])  # lecteur ouvert
    assert _compter_vide == 1
    index = IndexVectorielSQLite(base, "essai", 3)
    with base.transaction():
        index.inserer_lot_sync([("p1", [1.0, 0.0, 0.0], "s")])
    assert base.lire(lambda c: c.execute("SELECT vec_version()").fetchone()[0])
    base.fermer()


def test_executeur_dedie_et_contexte_transmis() -> None:
    variable: contextvars.ContextVar[str] = contextvars.ContextVar("v", default="")

    def lire() -> tuple[str, str]:
        return threading.current_thread().name, variable.get()

    async def scenario() -> tuple[str, str]:
        variable.set("trace-1")
        return await en_fil_rag(lire)

    nom, valeur = asyncio.run(scenario())
    assert nom.startswith("estran-rag") and valeur == "trace-1"
