"""ULID : triables dans le temps, uniques sans coordination (spécifications techniques, 5.1)."""

from datetime import UTC, datetime

import pytest

from estran.persistance.identifiants import (
    GenerateurUlid,
    est_ulid,
    horodatage_ulid,
    nouvel_ulid,
)


def test_format_crockford() -> None:
    u = nouvel_ulid()
    assert len(u) == 26
    assert est_ulid(u)
    assert not set(u) & set("ILOU")


def test_monotone_dans_la_meme_milliseconde() -> None:
    gen = GenerateurUlid()
    ids = [gen.nouveau(temps_ms=1_000) for _ in range(1000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == 1000


def test_l_horloge_qui_recule_ne_casse_pas_l_ordre() -> None:
    gen = GenerateurUlid()
    a = gen.nouveau(temps_ms=5_000)
    b = gen.nouveau(temps_ms=4_000)
    assert b > a


def test_horodatage_decode() -> None:
    gen = GenerateurUlid()
    instant = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)
    u = gen.nouveau(temps_ms=int(instant.timestamp() * 1000))
    assert horodatage_ulid(u) == instant


@pytest.mark.parametrize("mauvais", ["", "0" * 25, "U" * 26, "8" + "0" * 25])
def test_ulid_invalides(mauvais: str) -> None:
    assert not est_ulid(mauvais)
