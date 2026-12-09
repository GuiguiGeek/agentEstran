"""EF-PLA-01 : expressions cron à cinq champs, fuseaux et changements d'heure (ADR 0026)."""

from datetime import UTC, datetime, timedelta

import pytest

from estran.core.cron import ExpressionCron, fuseau
from estran.interfaces.erreurs import ErreurConfiguration

PARIS = fuseau("Europe/Paris")


def suites(expression: str, depart: datetime, n: int, zone: object = PARIS) -> list[datetime]:
    e = ExpressionCron.analyser(expression)
    resultat, t = [], depart
    for _ in range(n):
        suivante = e.suivante(t, zone)  # type: ignore[arg-type]
        assert suivante is not None
        resultat.append(suivante)
        t = suivante
    return resultat


def test_ef_pla_01_jours_ouvres_a_8h_heure_de_paris() -> None:
    depart = datetime(2026, 12, 4, 12, tzinfo=UTC)  # vendredi
    dates = [d.astimezone(PARIS) for d in suites("0 8 * * mon-fri", depart, 3)]
    assert [(d.day, d.hour, d.minute) for d in dates] == [(7, 8, 0), (8, 8, 0), (9, 8, 0)]


@pytest.mark.parametrize(
    ("expression", "attendus"),
    [
        ("*/20 * * * *", [20, 40, 0]),
        ("5,35 * * * *", [5, 35, 5]),
        ("10-12 * * * *", [10, 11, 12]),
        ("@hourly", [0, 0, 0]),
    ],
)
def test_ef_pla_01_listes_intervalles_pas_et_raccourcis(
    expression: str, attendus: list[int]
) -> None:
    depart = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    assert [d.minute for d in suites(expression, depart, 3, None)] == attendus


def test_ef_pla_01_jour_du_mois_ou_jour_de_semaine() -> None:
    # Le 1er du mois OU un lundi (règle de cron quand les deux champs sont restreints).
    depart = datetime(2026, 11, 28, tzinfo=UTC)
    jours = [d.astimezone(PARIS).day for d in suites("0 12 1 * mon", depart, 3)]
    assert jours == [30, 1, 7]


def test_ef_pla_01_dimanche_vaut_0_ou_7() -> None:
    a = ExpressionCron.analyser("0 0 * * 7")
    b = ExpressionCron.analyser("0 0 * * sun")
    assert a.jours_semaine == b.jours_semaine == frozenset({0})


def test_ef_pla_01_heure_sautee_puis_heure_repetee() -> None:
    printemps = suites("30 2 * * *", datetime(2026, 3, 28, 12, tzinfo=UTC), 2)
    assert printemps[0].astimezone(PARIS).hour == 3  # 2 h 30 n'existe pas le 29 mars
    assert printemps[1].astimezone(PARIS).hour == 2
    automne = suites("30 2 * * *", datetime(2026, 10, 24, 12, tzinfo=UTC), 2)
    assert automne[1] - automne[0] == timedelta(hours=25)  # une seule fois le 25 octobre


def test_ef_pla_01_date_impossible_et_occurrences() -> None:
    depart = datetime(2026, 12, 1, tzinfo=UTC)
    assert ExpressionCron.analyser("0 0 31 2 *").suivante(depart) is None
    e = ExpressionCron.analyser("0 9 * * mon-fri")
    assert e.occurrences(depart, depart + timedelta(days=30), PARIS) == 22


@pytest.mark.parametrize("texte", ["* * * *", "60 * * * *", "* * * 13 *", "*/0 * * * *", "x"])
def test_ef_pla_01_expression_invalide_refusee(texte: str) -> None:
    with pytest.raises(ErreurConfiguration):
        ExpressionCron.analyser(texte)


def test_fuseau_inconnu_refuse() -> None:
    with pytest.raises(ErreurConfiguration):
        fuseau("Lune/Tranquillite")
