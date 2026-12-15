"""Lectures du monitoring pour l'API locale (lot 5, ADR 0034) : machine, coûts, propositions.

Lecture seule, sur des connexions SQLite ``mode=ro`` : l'API ne gêne jamais les écrivains
(superviseur, agents). Les séries longues sont regroupées côté base pour rester sous
``POINTS_MAX`` points, quelle que soit la période (ET-UI-05 : agrégation au-delà).
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from estran.core.proactif import PREFIXE_MOTIF_PROPOSITION
from estran.interfaces.types import Alerte, Carte, EtatCarte
from estran.persistance.moteur import connecter_lecture_seule

__all__ = [
    "POINTS_MAX",
    "alerte_vers_dict",
    "couts",
    "est_proposition",
    "serie_machine",
]

#: Points au plus d'une série renvoyée à l'interface.
POINTS_MAX = 360
FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def _lecture(chemin: Path) -> sqlite3.Connection:
    return connecter_lecture_seule(chemin)


def _iso(valeur: str | None) -> str | None:
    if valeur is None:
        return None
    try:
        return datetime.strptime(valeur, FORMAT).replace(tzinfo=UTC).isoformat()
    except ValueError:
        return valeur


def serie_machine(
    telemetrie: Path, minutes: int, maintenant: datetime | None = None
) -> dict[str, Any]:
    """Relevés de la machine des ``minutes`` dernières minutes, moyennés par tranche
    (maximum pour le disque et la température), et le dernier relevé tel quel."""
    maintenant = maintenant or datetime.now(UTC)
    depuis = (maintenant - timedelta(minutes=minutes)).strftime(FORMAT)
    tranche = max(10, (minutes * 60) // POINTS_MAX)
    vide: dict[str, Any] = {"tranche_s": tranche, "points": [], "dernier": None}
    if not telemetrie.is_file():
        return vide
    with closing(_lecture(telemetrie)) as cnx:
        try:
            lignes = cnx.execute(
                "SELECT MIN(instant), AVG(cpu_pourcent), AVG(ram_pourcent), "
                "MAX(disque_pourcent), MAX(temperature_c) FROM mesure_machine "
                "WHERE instant >= ? "
                "GROUP BY CAST(strftime('%s', substr(instant, 1, 19)) AS INTEGER) / ? "
                "ORDER BY 1",
                (depuis, tranche),
            ).fetchall()
            dernier = cnx.execute(
                "SELECT instant, cpu_pourcent, ram_pourcent, ram_utilisee_mo, ram_totale_mo, "
                "disque_pourcent, disque_libre_go, temperature_c FROM mesure_machine "
                "ORDER BY instant DESC LIMIT 1"
            ).fetchone()
        except sqlite3.Error:
            return vide
    points = [
        {
            "instant": _iso(instant),
            "cpu": round(cpu, 1),
            "ram": round(ram, 1),
            "disque": round(disque, 1),
            "temperature": None if temp is None else round(temp, 1),
        }
        for instant, cpu, ram, disque, temp in lignes
    ]
    resume: dict[str, Any] | None = None
    if dernier is not None:
        cles = ("instant", "cpu", "ram", "ram_utilisee_mo", "ram_totale_mo", "disque",
                "disque_libre_go", "temperature")  # fmt: skip
        resume = dict(zip(cles, dernier, strict=True))
        resume["instant"] = _iso(dernier[0])
    return {"tranche_s": tranche, "points": points, "dernier": resume}


def couts(commun: Path, jours: int, maintenant: datetime | None = None) -> dict[str, Any]:
    """Dépenses des ``jours`` derniers jours (UTC) : par jour et par modèle (barres empilées,
    EF-VIS-05), et totaux par modèle, agent et projet."""
    maintenant = maintenant or datetime.now(UTC)
    premier = (maintenant - timedelta(days=jours - 1)).date()
    dates = [(premier + timedelta(days=i)).isoformat() for i in range(jours)]
    resultat: dict[str, Any] = {
        "jours": dates, "series": [], "par_modele": [], "par_agent": [], "par_projet": [],
        "total": 0.0, "tokens": 0,
    }  # fmt: skip
    if not commun.is_file():
        return resultat
    depuis = datetime.combine(premier, datetime.min.time(), UTC).strftime(FORMAT)
    with closing(_lecture(commun)) as cnx:
        try:
            lignes = cnx.execute(
                "SELECT substr(date, 1, 10), modele, agent, COALESCE(projet, ''), SUM(cout), "
                "SUM(tokens_entree + tokens_sortie) FROM consommation WHERE date >= ? "
                "GROUP BY 1, 2, 3, 4",
                (depuis,),
            ).fetchall()
        except sqlite3.Error:
            return resultat
    par_jour: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    totaux: dict[str, dict[str, list[float]]] = {
        "modele": defaultdict(lambda: [0.0, 0.0]),
        "agent": defaultdict(lambda: [0.0, 0.0]),
        "projet": defaultdict(lambda: [0.0, 0.0]),
    }
    for jour, modele, agent, projet, cout, tokens in lignes:
        cout, tokens = float(cout or 0), int(tokens or 0)
        par_jour[modele][jour] += cout
        for cle, valeur in (("modele", modele), ("agent", agent), ("projet", projet or "—")):
            totaux[cle][valeur][0] += cout
            totaux[cle][valeur][1] += tokens
        resultat["total"] += cout
        resultat["tokens"] += tokens
    resultat["series"] = [
        {"nom": modele, "valeurs": [round(par_jour[modele].get(j, 0.0), 6) for j in dates]}
        for modele in sorted(par_jour, key=lambda m: -sum(par_jour[m].values()))
    ]
    for cle, sortie in (("modele", "par_modele"), ("agent", "par_agent"), ("projet", "par_projet")):
        resultat[sortie] = [
            {"nom": nom, "cout": round(c, 6), "tokens": int(t)}
            for nom, (c, t) in sorted(totaux[cle].items(), key=lambda x: -x[1][0])
        ]
    resultat["total"] = round(resultat["total"], 6)
    return resultat


def est_proposition(carte: Carte) -> bool:
    """Carte proposée par la recherche proactive, en attente de décision (ADR 0033)."""
    return carte.etat is EtatCarte.BLOQUE and (carte.motif or "").startswith(
        PREFIXE_MOTIF_PROPOSITION
    )


def alerte_vers_dict(alerte: Alerte) -> dict[str, Any]:
    donnees = alerte.model_dump(mode="json")
    donnees["active"] = alerte.active
    return donnees
