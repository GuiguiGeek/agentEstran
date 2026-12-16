"""Lectures des vues de monitoring, deuxième partie du lot 5 (ADR 0037).

Toutes en lecture seule (SQLite ``mode=ro``), à partir de ce qui existe déjà :

- ``telemetrie.db`` (spans et agrégats) : carte des composants (EF-VIS-01), chronologie
  (EF-VIS-02), cascade d'une trace (EF-VIS-03, EF-TDB-04), contexte (EF-VIS-04), routage
  (EF-VIS-06), RAG (EF-VIS-08) ;
- ``agent.db`` de chaque agent : mémoire (EF-VIS-07), kanban (EF-VIS-09), reçus des cartes
  (EF-TDB-06) ;
- ``commun.db`` : échanges entre agents (EF-VIS-10).

Les filtres communs (EF-TDB-03) sont ceux de :class:`Filtres`. Au-delà de ``SPANS_MAX`` spans,
la chronologie est tronquée aux plus récents et le dit (ET-UI-05).
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from estran.core.plan import OUTIL_PLAN, normaliser
from estran.interfaces.types import Carte, EtatCarte
from estran.persistance import DossierDonnees
from estran.persistance.moteur import connecter_lecture_seule
from estran.persistance.objets import MagasinObjets

__all__ = [
    "OUTILS_FICHIERS",
    "SPANS_MAX",
    "FichierIndisponible",
    "Filtres",
    "carte_composants",
    "chronologie",
    "detail_carte",
    "fichier_carte",
    "fichiers_carte",
    "livrables_cartes",
    "recus_carte",
    "suivi_carte",
    "trace",
    "vue_contexte",
    "vue_inter_agents",
    "vue_kanban",
    "vue_memoire",
    "vue_rag",
    "vue_routage",
]

SPANS_MAX = 10_000
FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
#: Un module est « actif » s'il a émis un span depuis moins longtemps.
ACTIF_S = 60


@dataclass(frozen=True)
class Filtres:
    """Filtres communs à toutes les vues (EF-TDB-03)."""

    minutes: int = 60
    agent: str | None = None
    projet: str | None = None
    carte: str | None = None
    module: str | None = None
    maintenant: datetime | None = None

    @property
    def fin(self) -> datetime:
        return self.maintenant or datetime.now(UTC)

    @property
    def debut(self) -> datetime:
        return self.fin - timedelta(minutes=self.minutes)

    def clauses(self, prefixe: str = "") -> tuple[str, list[Any]]:
        """``WHERE`` sur la table ``span`` (période et filtres renseignés)."""
        conditions = [f"{prefixe}debut >= ?", f"{prefixe}debut <= ?"]
        valeurs: list[Any] = [_horodatage(self.debut), _horodatage(self.fin)]
        for colonne in ("agent", "projet", "carte", "module"):
            valeur = getattr(self, colonne)
            if valeur:
                conditions.append(f"{prefixe}{colonne} = ?")
                valeurs.append(valeur)
        return " AND ".join(conditions), valeurs


def _horodatage(instant: datetime) -> str:
    return instant.astimezone(UTC).strftime(FORMAT)


def _parse_dt(valeur: str) -> datetime:
    """Parse un horodatage ISO-8601 (avec ou sans microsecondes) en UTC."""
    instant = datetime.fromisoformat(valeur)
    return instant.replace(tzinfo=UTC) if instant.tzinfo is None else instant.astimezone(UTC)


def _iso(valeur: str | None) -> str | None:
    if valeur is None:
        return None
    try:
        return _parse_dt(valeur).isoformat()
    except ValueError:
        return valeur


@contextmanager
def _lecture(chemin: Path) -> Iterator[sqlite3.Connection | None]:
    """Connexion en lecture seule, ou ``None`` si la base n'existe pas encore."""
    if not chemin.is_file():
        yield None
        return
    with closing(connecter_lecture_seule(chemin)) as cnx:
        yield cnx


def _requete(
    cnx: sqlite3.Connection | None, sql: str, valeurs: list[Any] | tuple[Any, ...] = ()
) -> list[Any]:
    if cnx is None:
        return []
    try:
        return cnx.execute(sql, valeurs).fetchall()
    except sqlite3.Error:  # table absente (base pas encore migrée)
        return []


def _attributs(texte: str | None) -> dict[str, Any]:
    try:
        valeur = json.loads(texte or "{}")
    except ValueError:
        return {}
    return valeur if isinstance(valeur, dict) else {}


# --- Carte des composants (EF-VIS-01, ET-OBS-08) -----------------------------------------


def carte_composants(
    telemetrie: Path, agents: Mapping[str, Mapping[str, Any]], filtres: Filtres
) -> dict[str, Any]:
    """État de chaque module de chaque agent et flux entre modules sur la période.

    Un module est « erreur » si son dernier span est en erreur, « actif » s'il a émis depuis
    moins de ``ACTIF_S`` secondes, « inactif » sinon. Les flux sont les liens parent → enfant
    des spans entre deux modules différents d'un même agent, comptés sur la période.
    """
    ou, valeurs = filtres.clauses()
    with _lecture(telemetrie) as cnx:
        lignes = _requete(
            cnx,
            "SELECT COALESCE(agent, ''), module, COUNT(*), "
            "SUM(statut = 'erreur'), MAX(debut) FROM span "
            f"WHERE {ou} GROUP BY 1, 2",
            valeurs,
        )
        derniers = {
            (a, m): s
            for a, m, s in _requete(
                cnx,
                "SELECT a, module, statut FROM (SELECT COALESCE(agent, '') AS a, module, "
                "statut, ROW_NUMBER() OVER (PARTITION BY COALESCE(agent, ''), module "
                f"ORDER BY debut DESC) AS rang FROM span WHERE {ou}) WHERE rang = 1",
                valeurs,
            )
        }
        ou_e, valeurs_e = filtres.clauses("e.")
        flux = _requete(
            cnx,
            "SELECT COALESCE(e.agent, ''), p.module, e.module, COUNT(*) FROM span e "
            "JOIN span p ON p.id_span = e.id_parent "
            f"WHERE {ou_e} AND p.module != e.module GROUP BY 1, 2, 3",
            valeurs_e,
        )
    fin = filtres.fin
    noeuds = []
    for agent, module, nombre, erreurs, dernier in lignes:
        try:
            vu: datetime | None = _parse_dt(dernier)
        except (TypeError, ValueError):
            vu = None
        if derniers.get((agent, module)) == "erreur":
            etat = "erreur"
        elif vu is not None and (fin - vu).total_seconds() <= ACTIF_S:
            etat = "actif"
        else:
            etat = "inactif"
        noeuds.append({
            "agent": agent, "module": module, "etat": etat, "spans": int(nombre),
            "erreurs": int(erreurs or 0), "dernier": _iso(dernier),
        })  # fmt: skip
    noms = sorted({n["agent"] for n in noeuds} | set(agents))
    return {
        "agents": [
            {
                "nom": nom or "superviseur",
                "cle": nom,
                "etat": (agents.get(nom) or {}).get("etat", "inconnu" if nom else "superviseur"),
            }
            for nom in noms
            if not filtres.agent or nom == filtres.agent
        ],
        "modules": sorted(noeuds, key=lambda n: (n["agent"], n["module"])),
        "flux": [{"agent": a, "de": de, "vers": vers, "nombre": int(n)} for a, de, vers, n in flux],
    }


# --- Chronologie et cascade (EF-VIS-02, 03, EF-TDB-04) -----------------------------------


def chronologie(telemetrie: Path, filtres: Filtres, limite: int = SPANS_MAX) -> dict[str, Any]:
    """Spans de la période (les plus récents d'abord si tronqué), pour des couloirs par agent
    et par module."""
    ou, valeurs = filtres.clauses()
    with _lecture(telemetrie) as cnx:
        total = _requete(cnx, f"SELECT COUNT(*) FROM span WHERE {ou}", valeurs)
        lignes = _requete(
            cnx,
            "SELECT id_span, id_trace, module, nom, COALESCE(agent, ''), carte, debut, "
            f"duree_ms, statut FROM span WHERE {ou} ORDER BY debut DESC LIMIT ?",
            [*valeurs, limite],
        )
    spans = [
        {
            "id": i,
            "trace": t,
            "module": m,
            "nom": n,
            "agent": a,
            "carte": c,
            "debut": _iso(d),
            "duree_ms": dm or 0.0,
            "statut": s,
        }
        for i, t, m, n, a, c, d, dm, s in reversed(lignes)
    ]
    nombre = int(total[0][0]) if total else 0
    return {
        "debut": filtres.debut.isoformat(),
        "fin": filtres.fin.isoformat(),
        "total": nombre,
        "tronque": nombre > len(spans),
        "spans": spans,
    }


def trace(telemetrie: Path, id_trace: str) -> dict[str, Any] | None:
    """Tous les spans d'une trace avec leurs attributs (déjà masqués, ET-SEC-02), en arbre
    par ``parent``, pour la cascade dépliable."""
    with _lecture(telemetrie) as cnx:
        lignes = _requete(
            cnx,
            "SELECT id_span, id_parent, module, nom, COALESCE(agent, ''), projet, carte, "
            "debut, fin, duree_ms, statut, attributs FROM span WHERE id_trace = ? "
            "ORDER BY debut, id_span",
            (id_trace,),
        )
    if not lignes:
        return None
    spans = [
        {
            "id": i,
            "parent": p,
            "module": m,
            "nom": n,
            "agent": a,
            "projet": pr,
            "carte": c,
            "debut": _iso(d),
            "fin": _iso(f),
            "duree_ms": dm or 0.0,
            "statut": s,
            "attributs": _attributs(at),
        }
        for i, p, m, n, a, pr, c, d, f, dm, s, at in lignes
    ]
    connus = {s["id"] for s in spans}
    for s in spans:  # parent hors de la base (purge, échantillonnage) : rattaché à la racine
        if s["parent"] not in connus:
            s["parent"] = None
    return {"trace": id_trace, "spans": spans}


# --- Contexte (EF-VIS-04) ---------------------------------------------------------------


def vue_contexte(telemetrie: Path, filtres: Filtres) -> dict[str, Any]:
    """Taille du contexte à chaque tour, seuil et effet de chaque compaction."""
    ou, valeurs = filtres.clauses()
    with _lecture(telemetrie) as cnx:
        tours = _requete(
            cnx,
            "SELECT debut, COALESCE(agent, ''), carte, "
            "json_extract(attributs, '$.tokens_contexte') "
            f"FROM span WHERE {ou} AND nom = 'boucle.tour' "
            "AND json_extract(attributs, '$.tokens_contexte') IS NOT NULL ORDER BY debut",
            valeurs,
        )
        compactions = _requete(
            cnx,
            "SELECT debut, COALESCE(agent, ''), carte, attributs FROM span "
            f"WHERE {ou} AND nom = 'compaction.journal' ORDER BY debut",
            valeurs,
        )
    liste_compactions = []
    for d, a, c, at in compactions:
        x = _attributs(at)
        liste_compactions.append({
            "instant": _iso(d), "agent": a, "carte": c, "avant": x.get("tokens_avant"),
            "apres": x.get("tokens_apres"), "seuil": x.get("seuil"),
            "etapes": x.get("etapes") or [], "retires": x.get("retires"),
        })  # fmt: skip
    seuils = [c["seuil"] for c in liste_compactions if isinstance(c["seuil"], int | float)]
    return {
        "tours": [
            {"instant": _iso(d), "agent": a, "carte": c, "tokens": int(t)} for d, a, c, t in tours
        ],
        "compactions": liste_compactions,
        "seuil": seuils[-1] if seuils else None,
    }


# --- Routage (EF-VIS-06) ----------------------------------------------------------------


def vue_routage(telemetrie: Path, filtres: Filtres) -> dict[str, Any]:
    """Répartition par niveau, escalades (niveau initial → final) et taux de réussite."""
    ou, valeurs = filtres.clauses()
    with _lecture(telemetrie) as cnx:
        decisions = _requete(
            cnx,
            "SELECT id_trace, debut, json_extract(attributs, '$.niveau') FROM span "
            f"WHERE {ou} AND nom = 'boucle.routage' ORDER BY debut",
            valeurs,
        )
        escalades = _requete(
            cnx,
            f"SELECT COUNT(*) FROM span WHERE {ou} AND nom = 'routage.escalade'",
            valeurs,
        )
        recus = _requete(
            cnx,
            "SELECT id_trace, json_extract(attributs, '$.statut_boucle') FROM span "
            f"WHERE {ou} AND nom = 'boucle.executer'",
            valeurs,
        )
    statut_par_trace = dict(recus)
    niveaux: Counter[str] = Counter()
    reussites: Counter[str] = Counter()
    conclues: Counter[str] = Counter()
    # Une carte escaladée a plusieurs boucles ; la suite de ses niveaux se lit par carte.
    for id_trace, _debut, niveau in decisions:
        niveau = str(niveau or "inconnu")
        niveaux[niveau] += 1
        statut = statut_par_trace.get(id_trace)
        if statut is not None:
            conclues[niveau] += 1
            reussites[niveau] += statut == "terminee"
    with _lecture(telemetrie) as cnx:
        par_carte = _requete(
            cnx,
            "SELECT carte, GROUP_CONCAT(json_extract(attributs, '$.niveau'), '>') FROM "
            f"(SELECT carte, attributs FROM span WHERE {ou} AND nom = 'boucle.routage' "
            "AND carte IS NOT NULL ORDER BY debut) GROUP BY carte",
            valeurs,
        )
    flux: Counter[tuple[str, str]] = Counter()
    for _carte, suite in par_carte:
        etapes = [x for x in str(suite or "").split(">") if x]
        if etapes:
            flux[(etapes[0], etapes[-1])] += 1
    return {
        "niveaux": [
            {
                "niveau": n,
                "boucles": niveaux[n],
                "conclues": conclues[n],
                "reussies": reussites[n],
                "taux_reussite": round(reussites[n] / conclues[n], 3) if conclues[n] else None,
            }
            for n in sorted(niveaux)
        ],
        "escalades": int(escalades[0][0]) if escalades else 0,
        "flux": [
            {"initial": i, "final": f, "cartes": n}
            for (i, f), n in sorted(flux.items(), key=lambda x: -x[1])
        ],
    }


# --- RAG (EF-VIS-08) --------------------------------------------------------------------


BORNES_LATENCE_MS = (50, 100, 200, 500, 1000, 2000)


def vue_rag(telemetrie: Path, filtres: Filtres) -> dict[str, Any]:
    """Requêtes, contribution de chaque niveau, latences et état d'indexation des sources."""
    ou, valeurs = filtres.clauses()
    with _lecture(telemetrie) as cnx:
        requetes = _requete(
            cnx,
            f"SELECT duree_ms, attributs, statut FROM span WHERE {ou} AND nom = 'rag.rechercher'",
            valeurs,
        )
        indexations = _requete(
            cnx,
            "SELECT COALESCE(agent, ''), json_extract(attributs, '$.source'), MAX(debut), "
            "statut, duree_ms, attributs FROM span "
            f"WHERE {ou} AND nom = 'rag.indexer' GROUP BY 1, 2",
            valeurs,
        )
    contributions: Counter[str] = Counter()
    histogramme = [0] * (len(BORNES_LATENCE_MS) + 1)
    erreurs = 0
    for duree, attributs, statut in requetes:
        erreurs += statut == "erreur"
        for cle, valeur in _attributs(attributs).items():
            if cle.startswith("candidats_") and isinstance(valeur, int):
                contributions[cle.removeprefix("candidats_")] += valeur
        rang = next(
            (i for i, b in enumerate(BORNES_LATENCE_MS) if (duree or 0) <= b),
            len(BORNES_LATENCE_MS),
        )
        histogramme[rang] += 1
    libelles = [f"≤ {b} ms" for b in BORNES_LATENCE_MS] + [f"> {BORNES_LATENCE_MS[-1]} ms"]
    sources = []
    for agent, source, dernier, statut, duree, attributs in indexations:
        x = _attributs(attributs)
        sources.append({
            "agent": agent, "source": source, "derniere": _iso(dernier), "statut": statut,
            "duree_ms": duree, "documents": x.get("documents"),
            "nouvelles": x.get("nouvelles"), "supprimees": x.get("supprimees"),
        })  # fmt: skip
    return {
        "requetes": len(requetes),
        "erreurs": erreurs,
        "contributions": [{"niveau": n, "candidats": c} for n, c in sorted(contributions.items())],
        "latences": [
            {"tranche": t, "requetes": n} for t, n in zip(libelles, histogramme, strict=True)
        ],
        "sources": sorted(sources, key=lambda s: (s["agent"], str(s["source"]))),
    }


# --- Mémoire et kanban, par agent (EF-VIS-07, 09) -------------------------------------


def vue_memoire(dossier: DossierDonnees, filtres: Filtres) -> dict[str, Any]:
    """Écritures du curateur par destination et par jour, taille des étages, file de
    validation."""
    jours = max(1, filtres.minutes // 1440 or 1)
    depuis = _horodatage(filtres.fin - timedelta(days=jours))
    ecritures: dict[str, Counter[str]] = defaultdict(Counter)
    etages: Counter[str] = Counter()
    file: list[dict[str, Any]] = []
    for agent in _agents(dossier, filtres):
        with _lecture(dossier.agent_db(agent)) as cnx:
            for jour, cible, n in _requete(
                cnx,
                "SELECT substr(cree_le, 1, 10), cible, COUNT(*) FROM ecriture_curation "
                "WHERE cree_le >= ? AND annulee = 0 GROUP BY 1, 2",
                (depuis,),
            ):
                ecritures[cible][jour] += int(n)
            for etage, n in _requete(
                cnx, "SELECT etage, COUNT(*) FROM souvenir WHERE statut = 'actif' GROUP BY 1"
            ):
                etages[etage] += int(n)
            for id_, cree, motif, projet, element in _requete(
                cnx,
                "SELECT id, cree_le, motif, projet, element FROM demande_validation "
                "WHERE statut = 'en_attente' ORDER BY cree_le DESC LIMIT 100",
            ):
                x = _attributs(element)
                file.append({
                    "id": id_, "agent": agent, "cree_le": _iso(cree), "motif": motif,
                    "projet": projet,
                    "resume": str(x.get("contenu") or x.get("enonce") or "")[:300],
                })  # fmt: skip
    dates = [(filtres.fin - timedelta(days=jours - 1 - i)).date().isoformat() for i in range(jours)]
    return {
        "jours": dates,
        "ecritures": [
            {"cible": c, "valeurs": [ecritures[c].get(d, 0) for d in dates]}
            for c in sorted(ecritures)
        ],
        "etages": [{"etage": e, "souvenirs": n} for e, n in sorted(etages.items())],
        "file_validation": file,
    }


def _agents(dossier: DossierDonnees, filtres: Filtres) -> list[str]:
    agents = dossier.agents_existants()
    return [a for a in agents if not filtres.agent or a == filtres.agent]


def vue_kanban(dossier: DossierDonnees, filtres: Filtres) -> dict[str, Any]:
    """Cartes par état, débit par jour, temps de cycle et flux cumulé.

    Deux flux cumulés : cartes créées et terminées (dates de création et de dernière
    modification, ADR 0037), et nombre de cartes dans chaque état à la fin de chaque jour,
    lu dans l'historique ``transition_carte`` (ADR 0048). Une carte née avant cet historique
    compte dans son état actuel depuis sa création.
    """
    jours = max(1, filtres.minutes // 1440 or 1)
    debut = (filtres.fin - timedelta(days=jours - 1)).date()
    dates = [(debut + timedelta(days=i)).isoformat() for i in range(jours)]
    par_etat: Counter[str] = Counter()
    creees: Counter[str] = Counter()
    terminees: Counter[str] = Counter()
    cycles: list[float] = []
    avant_creees = avant_terminees = 0
    etats_jour: dict[str, list[int]] = defaultdict(lambda: [0] * len(dates))
    for agent in _agents(dossier, filtres):
        with _lecture(dossier.agent_db(agent)) as cnx:
            projet = ""
            valeurs: list[Any] = []
            if filtres.projet:
                projet = " AND projet_id IN (SELECT id FROM projet WHERE nom = ?)"
                valeurs.append(filtres.projet)
            for etat, n in _requete(
                cnx, f"SELECT etat, COUNT(*) FROM carte WHERE 1 = 1{projet} GROUP BY 1", valeurs
            ):
                par_etat[etat] += int(n)
            for cree, modifie, etat, premiere in _requete(
                cnx,
                "SELECT c.cree_le, c.modifie_le, c.etat, "
                "(SELECT MIN(b.debut) FROM boucle b WHERE b.carte_id = c.id) FROM carte c "
                f"WHERE 1 = 1{projet}",
                valeurs,
            ):
                jour_cree = cree[:10]
                if jour_cree < dates[0]:
                    avant_creees += 1
                else:
                    creees[jour_cree] += 1
                if etat != "termine":
                    continue
                jour_fin = modifie[:10]
                if jour_fin < dates[0]:
                    avant_terminees += 1
                else:
                    terminees[jour_fin] += 1
                    try:
                        depart = _parse_dt(premiere or cree)
                        fin = _parse_dt(modifie)
                    except (TypeError, ValueError):
                        continue
                    cycles.append(max(0.0, (fin - depart).total_seconds() / 3600))
            _etats_par_jour(cnx, projet, valeurs, dates, etats_jour)
    cumul_c, cumul_t = avant_creees, avant_terminees
    flux_creees, flux_terminees = [], []
    for d in dates:
        cumul_c += creees.get(d, 0)
        cumul_t += terminees.get(d, 0)
        flux_creees.append(cumul_c)
        flux_terminees.append(cumul_t)
    cycles.sort()
    return {
        "par_etat": [{"etat": e, "cartes": n} for e, n in sorted(par_etat.items())],
        "jours": dates,
        "debit": [terminees.get(d, 0) for d in dates],
        "flux_cumule": {"creees": flux_creees, "terminees": flux_terminees},
        "flux_par_etat": [
            {"etat": e.value, "valeurs": etats_jour[e.value]}
            for e in EtatCarte
            if any(etats_jour.get(e.value, ()))
        ],
        "temps_cycle_h": {
            "cartes": len(cycles),
            "median": round(cycles[len(cycles) // 2], 2) if cycles else None,
            "max": round(cycles[-1], 2) if cycles else None,
        },
    }


def _etats_par_jour(
    cnx: sqlite3.Connection | None,
    projet: str,
    valeurs: list[Any],
    dates: list[str],
    etats_jour: dict[str, list[int]],
) -> None:
    """Ajoute à ``etats_jour`` l'état de chaque carte à la fin de chaque jour (ADR 0048)."""
    historique: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for id_carte, le, vers in _requete(
        cnx,
        "SELECT t.carte_id, t.le, t.vers FROM transition_carte t JOIN carte c "
        f"ON c.id = t.carte_id WHERE 1 = 1{projet.replace('projet_id', 'c.projet_id')} "
        "ORDER BY t.le, t.rowid",
        valeurs,
    ):
        historique[id_carte].append((le, vers))
    for id_carte, cree, modifie, etat in _requete(
        cnx, f"SELECT id, cree_le, modifie_le, etat FROM carte WHERE 1 = 1{projet}", valeurs
    ):
        etapes = historique.get(id_carte) or [(cree, etat)]
        if etapes[-1][1] != etat:  # état changé hors du kanban (import, réparation)
            etapes = [*etapes, (modifie, etat)]
        i, courant = 0, None
        for j, jour in enumerate(dates):
            fin = f"{jour}T23:59:59.999999Z"
            while i < len(etapes) and etapes[i][0] <= fin:
                courant = etapes[i][1]
                i += 1
            if courant is not None:
                etats_jour[courant][j] += 1


# --- Reçus (EF-TDB-06) ------------------------------------------------------------------


def recus_carte(dossier: DossierDonnees, agent: str, id_carte: str) -> list[dict[str, Any]]:
    """Reçus des boucles d'une carte, de la plus récente à la plus ancienne."""
    magasin = MagasinObjets(dossier.objets)
    resultat = []
    with _lecture(dossier.agent_db(agent)) as cnx:
        for id_boucle, debut, statut, recu in _requete(
            cnx,
            "SELECT id, debut, statut, recu FROM boucle WHERE carte_id = ? ORDER BY debut DESC",
            (id_carte,),
        ):
            donnees: dict[str, Any] | None = None
            if recu:
                try:
                    donnees = json.loads(magasin.lire(recu))
                except (OSError, ValueError, KeyError):
                    donnees = None
            tours = _tours_boucle(cnx, magasin, id_boucle)
            if donnees is not None and not donnees.get("resultat"):
                # Reçu antérieur à l'ADR 0057 : le livrable se relit dans le dernier tour.
                donnees["resultat"] = _livrable_des_tours(tours)
            resultat.append({
                "boucle": id_boucle, "debut": _iso(debut), "statut": statut, "recu": donnees,
                "tours": tours,
            })  # fmt: skip
    return resultat


# --- Détail d'une carte (ADR 0060) ------------------------------------------------------

#: Outils qui écrivent ou suppriment un fichier : leurs actions faites donnent les fichiers
#: produits par une carte.
OUTILS_FICHIERS = {"ecrire_fichier": "ecrit", "supprimer_fichier": "supprime"}
#: Outils dont les actions sont des notifications au propriétaire.
OUTILS_NOTIFICATION = frozenset({"notifier_proprietaire"})
#: Longueur (caractères) d'un résultat d'action servi à l'interface.
LONGUEUR_RESULTAT_ACTION = 2000


def _actions_carte(
    cnx: sqlite3.Connection | None, magasin: MagasinObjets, id_carte: str
) -> list[dict[str, Any]]:
    """Actions de toutes les boucles d'une carte, de la plus ancienne à la plus récente."""
    actions: list[dict[str, Any]] = []
    for id_boucle, outil, parametres, statut, empreinte, cree_le in _requete(
        cnx,
        "SELECT a.boucle_id, a.outil, a.parametres_masques, a.statut, a.resultat, a.cree_le "
        "FROM action a JOIN boucle b ON b.id = a.boucle_id WHERE b.carte_id = ? "
        "ORDER BY a.cree_le, a.rowid",
        (id_carte,),
    ):
        try:
            valeurs = json.loads(parametres) if isinstance(parametres, str) else parametres
        except ValueError:
            valeurs = {}
        resultat = ""
        if empreinte:
            try:
                resultat = magasin.lire(empreinte).decode("utf-8", "replace")
            except (OSError, KeyError, AttributeError):
                resultat = ""
        if len(resultat) > LONGUEUR_RESULTAT_ACTION:
            reste = len(resultat) - LONGUEUR_RESULTAT_ACTION
            resultat = resultat[:LONGUEUR_RESULTAT_ACTION] + f"\n[… {reste} caractères tronqués]"
        actions.append({
            "boucle": id_boucle, "outil": outil, "statut": statut, "date": _iso(cree_le),
            "parametres": valeurs if isinstance(valeurs, dict) else {}, "resultat": resultat,
        })  # fmt: skip
    return actions


def plan_carte(actions: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Plan coché et mémo de la dernière boucle de la carte (ADR 0087), rejoués depuis ses
    appels réussis de l'outil plan ; ``None`` si elle n'en a pas."""
    plan: list[dict[str, str]] = []
    memo = ""
    boucle: str | None = None
    for action in actions:
        if action["boucle"] != boucle:
            boucle, plan, memo = action["boucle"], [], ""
        if action["outil"] != OUTIL_PLAN or action["statut"] != "faite":
            continue
        with suppress(ValueError):
            plan, memo, _ = normaliser(action["parametres"], plan, memo)
    if not plan and not memo:
        return None
    return {"etapes": plan, "memo": memo}


def fichiers_carte(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fichiers écrits ou supprimés par la carte : dernière opération faite par chemin."""
    fichiers: dict[str, dict[str, Any]] = {}
    for action in actions:
        operation = OUTILS_FICHIERS.get(action["outil"])
        chemin = action["parametres"].get("chemin")
        if operation is None or action["statut"] != "faite" or not isinstance(chemin, str):
            continue
        fichiers.pop(chemin, None)  # l'ordre suit la dernière opération
        fichiers[chemin] = {"chemin": chemin, "operation": operation, "date": action["date"]}
    return list(fichiers.values())


def _approbations_carte(commun: Path, agent: str, id_carte: str) -> list[dict[str, Any]]:
    colonnes = (
        "id", "nature", "outil", "parametres", "categories", "raison", "consequences",
        "cout_estime", "cree_le", "expiration", "reponse", "auteur", "canal", "commentaire",
        "repondu_le",
    )  # fmt: skip
    demandes: list[dict[str, Any]] = []
    with _lecture(commun) as cnx:
        for ligne in _requete(
            cnx,
            f"SELECT {', '.join(colonnes)} FROM demande_approbation "
            "WHERE agent = ? AND carte = ? ORDER BY cree_le",
            (agent, id_carte),
        ):
            d = dict(zip(colonnes, ligne, strict=True))
            for cle in ("parametres", "categories"):
                try:
                    d[cle] = json.loads(d[cle]) if isinstance(d[cle], str) else d[cle]
                except ValueError:
                    d[cle] = None
            for cle in ("cree_le", "expiration", "repondu_le"):
                d[cle] = _iso(d[cle])
            demandes.append(d)
    return demandes


def detail_carte(dossier: DossierDonnees, agent: str, id_carte: str) -> dict[str, Any]:
    """Tout ce qu'une carte a produit : boucles (reçu, tours), actions, fichiers,
    notifications, demandes d'approbation (EF-TDB-06, ADR 0060)."""
    magasin = MagasinObjets(dossier.objets)
    with _lecture(dossier.agent_db(agent)) as cnx:
        actions = _actions_carte(cnx, magasin, id_carte)
    notifications = [
        {"texte": str(a["parametres"].get("texte", "")), "statut": a["statut"],
         "date": a["date"]}
        for a in actions if a["outil"] in OUTILS_NOTIFICATION
    ]  # fmt: skip
    return {
        "boucles": recus_carte(dossier, agent, id_carte),
        "actions": actions,
        "fichiers": fichiers_carte(actions),
        "notifications": notifications,
        "approbations": _approbations_carte(dossier.commun_db, agent, id_carte),
    }


#: Longueur (caractères) du livrable montré dans une conversation (ADR 0078).
LONGUEUR_LIVRABLE_CONVERSATION = 20_000
#: Dernières actions montrées dans le suivi d'une tâche.
ACTIONS_SUIVI = 8


def suivi_carte(dossier: DossierDonnees, agent: str, id_carte: str) -> dict[str, Any]:
    """Ce qu'une conversation montre d'une tâche (ADR 0078) : dernières actions (sans leurs
    résultats), fichiers produits, notifications, demandes d'approbation, nombre de boucles
    et livrable de la dernière boucle close."""
    magasin = MagasinObjets(dossier.objets)
    with _lecture(dossier.agent_db(agent)) as cnx:
        actions = _actions_carte(cnx, magasin, id_carte)
        boucles = [
            {"debut": _iso(debut), "fin": _iso(fin), "statut": statut}
            for debut, fin, statut in _requete(
                cnx, "SELECT debut, fin, statut FROM boucle WHERE carte_id = ? ORDER BY debut",
                (id_carte,),
            )
        ]  # fmt: skip
    livrable = livrables_cartes(dossier, agent, [id_carte], LONGUEUR_LIVRABLE_CONVERSATION)
    return {
        "boucles": boucles,
        "actions": [
            {"outil": a["outil"], "statut": a["statut"], "date": a["date"]}
            for a in actions[-ACTIONS_SUIVI:]
        ],
        "nb_actions": len(actions),
        "fichiers": fichiers_carte(actions),
        "notifications": [
            {
                "texte": str(a["parametres"].get("texte", "")),
                "statut": a["statut"],
                "date": a["date"],
            }
            for a in actions
            if a["outil"] in OUTILS_NOTIFICATION
        ],
        "approbations": _approbations_carte(dossier.commun_db, agent, id_carte),
        "livrable": livrable.get(id_carte, ""),
        "plan": plan_carte(actions),
    }


# --- Ce que fait une carte, en une ligne (ADR 0083) -------------------------------------

#: Longueur maximale d'un argument cité dans une phrase d'action.
LONGUEUR_ARGUMENT = 60


def _cite(valeur: Any) -> str:
    texte = " ".join(str(valeur or "").split())
    return texte if len(texte) <= LONGUEUR_ARGUMENT else texte[: LONGUEUR_ARGUMENT - 1] + "…"


def phrase_action(outil: str, parametres: dict[str, Any]) -> str:
    """Une action d'agent en langage courant : « Écrit docs/adr/0081.md », « Cherche sur le
    web « marées » »… Un outil inconnu (serveur MCP) garde son nom."""
    p = {k: _cite(v) for k, v in parametres.items() if isinstance(v, (str, int, float))}
    chemin = p.get("chemin", "")
    depot = f" {p['depot']}" if p.get("depot") else ""
    motif = p.get("texte") or p.get("motif", "*")
    hote = urlsplit(str(parametres.get("url") or "")).hostname or p.get("url", "")
    phrases: dict[str, Callable[[], str]] = {
        "lire_fichier": lambda: f"Lit {chemin}",
        "ecrire_fichier": lambda: f"Écrit {chemin}",
        "supprimer_fichier": lambda: f"Supprime {chemin}",
        "lister_dossier": lambda: f"Parcourt {chemin or 'le dossier de travail'}",
        "chercher_fichiers": lambda: f"Cherche des fichiers « {motif} »",
        "chercher_web": lambda: f"Cherche sur le web « {p.get('requete', '')} »",
        "lire_page": lambda: f"Lit une page de {hote}",
        "chercher_documents": lambda: f"Cherche dans les connaissances « {p.get('requete', '')} »",
        "lister_cartes": lambda: "Consulte le kanban",
        OUTIL_PLAN: lambda: "Met à jour son plan",
        "creer_carte": lambda: f"Crée la carte « {p.get('titre', '')} »",
        "notifier_proprietaire": lambda: "Vous écrit un message",
        "envoyer_message_agent": lambda: f"Écrit à {p.get('destinataire', 'un autre agent')}",
        "executer_commande": lambda: f"Lance « {p.get('commande', '')} »",
        "executer_code": lambda: f"Exécute du code {p.get('langage', 'python')}",
        "git_preparer": lambda: f"Prépare le dépôt{depot}",
        "git_etat": lambda: f"Consulte l'état du dépôt{depot}",
        "git_enregistrer": lambda: f"Enregistre « {p.get('message', '')} »",
        "git_publier": lambda: f"Publie « {p.get('titre', '')} »",
        "git_integrer": lambda: f"Intègre {p.get('branche', 'le travail d’un sous-agent')}",
    }
    construire = phrases.get(outil)
    return construire() if construire else f"Utilise l'outil {outil}"


def dernieres_actions(
    dossier: DossierDonnees, agent: str, ids: list[str]
) -> dict[str, dict[str, Any]]:
    """Dernière action de chaque carte (outil, paramètres masqués, statut, date), en une
    requête : de quoi dire ce que l'agent fait sans lire les résultats."""
    if not ids:
        return {}
    marques = ", ".join("?" for _ in ids)
    dernieres: dict[str, dict[str, Any]] = {}
    with _lecture(dossier.agent_db(agent)) as cnx:
        for carte, outil, parametres, statut, cree_le in _requete(
            cnx,
            "SELECT b.carte_id, a.outil, a.parametres_masques, a.statut, a.cree_le "
            f"FROM action a JOIN boucle b ON b.id = a.boucle_id WHERE b.carte_id IN ({marques}) "
            "ORDER BY a.cree_le, a.rowid",
            tuple(ids),
        ):
            try:
                valeurs = json.loads(parametres) if isinstance(parametres, str) else parametres
            except ValueError:
                valeurs = {}
            dernieres[carte] = {
                "outil": outil, "statut": statut, "date": _iso(cree_le),
                "parametres": valeurs if isinstance(valeurs, dict) else {},
            }  # fmt: skip
    return dernieres


def accords_attendus(commun: Path, agent: str) -> dict[str, dict[str, Any]]:
    """Demande d'approbation en attente la plus récente de chaque carte de l'agent."""
    attendus: dict[str, dict[str, Any]] = {}
    with _lecture(commun) as cnx:
        for carte, outil, nature, parametres in _requete(
            cnx,
            "SELECT carte, outil, nature, parametres FROM demande_approbation "
            "WHERE agent = ? AND reponse IS NULL ORDER BY cree_le",
            (agent,),
        ):
            try:
                valeurs = json.loads(parametres) if isinstance(parametres, str) else parametres
            except ValueError:
                valeurs = {}
            attendus[carte] = {
                "outil": outil or nature,
                "parametres": valeurs if isinstance(valeurs, dict) else {},
            }
    return attendus


def _minuscule(phrase: str) -> str:
    return phrase[:1].lower() + phrase[1:]


def resume_carte(carte: Carte, action: dict[str, Any] | None, accord: dict[str, Any] | None) -> str:
    """Ce qui se passe pour une carte, en une ligne (carte kanban, équipage)."""
    etat = carte.etat.value
    if etat == "a_faire":
        return "Pas encore commencée"
    if etat == "en_attente_approbation":
        if accord:
            demande = phrase_action(accord["outil"], accord["parametres"])
            return f"Attend votre accord : {_minuscule(demande)}"
        return "Attend votre accord"
    if etat == "en_validation":
        return "Contrôle du résultat"
    if etat == "bloque":
        return _cite(carte.motif) or "Bloquée"
    if etat == "annule":
        return f"Annulée : {_cite(carte.motif)}" if carte.motif else "Annulée"
    if etat == "termine":
        return "Résultat livré"
    if action is None:
        return "Commence"
    phrase = phrase_action(action["outil"], action["parametres"])
    return f"Échec : {_minuscule(phrase)}" if action["statut"] == "echouee" else phrase


def fichiers_cartes(dossier: DossierDonnees, agent: str, ids: list[str]) -> dict[str, list[str]]:
    """Fichiers encore présents qu'a écrits chaque carte (ADR 0084), dans l'ordre d'écriture."""
    if not ids:
        return {}
    marques = ", ".join("?" for _ in ids)
    outils = ", ".join("?" for _ in OUTILS_FICHIERS)
    par_carte: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with _lecture(dossier.agent_db(agent)) as cnx:
        for carte, outil, parametres, statut, cree_le in _requete(
            cnx,
            "SELECT b.carte_id, a.outil, a.parametres_masques, a.statut, a.cree_le "
            f"FROM action a JOIN boucle b ON b.id = a.boucle_id WHERE b.carte_id IN ({marques}) "
            f"AND a.outil IN ({outils}) ORDER BY a.cree_le, a.rowid",
            (*ids, *OUTILS_FICHIERS),
        ):
            try:
                valeurs = json.loads(parametres) if isinstance(parametres, str) else parametres
            except ValueError:
                valeurs = {}
            par_carte[carte].append({
                "outil": outil, "statut": statut, "date": _iso(cree_le),
                "parametres": valeurs if isinstance(valeurs, dict) else {},
            })  # fmt: skip
    return {
        carte: [f["chemin"] for f in fichiers_carte(actions) if f["operation"] == "ecrit"]
        for carte, actions in par_carte.items()
    }


def resumes_cartes(
    dossier: DossierDonnees, agent: str, cartes: list[Carte]
) -> dict[str, dict[str, Any]]:
    """Pour la carte kanban simplifiée : ce qui se passe en une ligne, et les fichiers
    produits d'une carte terminée."""
    actives = [c.id for c in cartes if c.etat is EtatCarte.EN_COURS]
    actions = dernieres_actions(dossier, agent, actives)
    attente = any(c.etat is EtatCarte.EN_ATTENTE_APPROBATION for c in cartes)
    accords = accords_attendus(dossier.commun_db, agent) if attente else {}
    terminees = [c.id for c in cartes if c.etat is EtatCarte.TERMINE][-200:]
    fichiers = fichiers_cartes(dossier, agent, terminees)
    return {
        c.id: {
            "resume": resume_carte(c, actions.get(c.id), accords.get(c.id)),
            "fichiers": fichiers.get(c.id, []),
        }
        for c in cartes
    }


def a_une_conversation(carte: Carte) -> bool:
    """Cartes suivies dans une conversation de l'accueil (ADR 0078)."""
    auteur = carte.auteur or "proprietaire"
    return not carte.parent and (auteur == "proprietaire" or auteur.startswith("declencheur:"))


#: Ordre de priorité pour dire ce que fait un agent : ce qui vous attend d'abord.
PRIORITE_EQUIPAGE = {"en_attente_approbation": 0, "en_cours": 1, "en_validation": 2, "bloque": 3}


def equipier(dossier: DossierDonnees, agent: str, cartes: list[Carte]) -> dict[str, Any]:
    """Ce que fait un agent (ADR 0083) : état (attend, travaille, controle, bloque, repos),
    la carte qui le résume, sa ligne d'action, et le nombre de cartes actives."""
    actives = sorted(
        (c for c in cartes if c.etat.value in PRIORITE_EQUIPAGE),
        key=lambda c: (PRIORITE_EQUIPAGE[c.etat.value], c.id),
    )
    if not actives:
        return {"agent": agent, "etat": "repos", "carte": None, "action": "Au repos",
                "depuis": None, "actives": 0}  # fmt: skip
    carte = actives[0]
    action = dernieres_actions(dossier, agent, [carte.id]).get(carte.id)
    accord = (
        accords_attendus(dossier.commun_db, agent).get(carte.id)
        if carte.etat.value == "en_attente_approbation"
        else None
    )
    etats = {"en_attente_approbation": "attend", "en_cours": "travaille",
             "en_validation": "controle", "bloque": "bloque"}  # fmt: skip
    return {
        "agent": agent,
        "etat": etats[carte.etat.value],
        "carte": {"id": carte.id, "titre": carte.titre, "conversation": a_une_conversation(carte)},
        "action": resume_carte(carte, action, accord),
        "depuis": action["date"] if action else None,
        "actives": len(actives),
    }


#: Taille (octets) au-delà de laquelle un fichier produit est servi tronqué.
TAILLE_FICHIER_MAX = 512 * 1024


class FichierIndisponible(Exception):
    """Fichier d'une carte qui ne peut pas être servi ; ``statut`` est le code HTTP."""

    def __init__(self, statut: int, message: str) -> None:
        super().__init__(message)
        self.statut = statut


def resoudre_fichier_carte(
    dossier: DossierDonnees, dossier_config: Path, agent: str, carte: Carte, chemin: str
) -> Path:
    """Chemin réel d'un fichier écrit par la carte (ADR 0060, 0084).

    Seul un chemin qu'une action faite de la carte a écrit est admis, résolu comme l'outil
    l'a résolu : dans le dossier de travail du projet ou un dossier autorisé d'outils.yaml.
    Aperçu, téléchargement et ouverture passent tous par ici.
    """
    from estran.core.outils import EspaceFichiers, charger_config_outils, nom_sur
    from estran.interfaces.erreurs import ErreurEstran

    with _lecture(dossier.agent_db(agent)) as cnx:
        actions = _actions_carte(cnx, MagasinObjets(dossier.objets), carte.id)
    connus = {f["chemin"]: f for f in fichiers_carte(actions)}
    if chemin not in connus:
        raise FichierIndisponible(404, "Ce fichier n'a pas été écrit par cette carte.")
    if connus[chemin]["operation"] == "supprime":
        raise FichierIndisponible(410, "Ce fichier a été supprimé par la carte.")
    try:
        config = charger_config_outils(dossier_config / "outils.yaml")
        travail = dossier.dossier_agent(agent) / "travail" / nom_sur(carte.projet or "general")
        reel = EspaceFichiers(travail, config.dossiers_projet(carte.projet)).resoudre(chemin)
    except ErreurEstran as exc:
        raise FichierIndisponible(403, str(exc)) from None
    if not reel.is_file():
        raise FichierIndisponible(404, "Fichier absent : déplacé ou supprimé depuis.")
    return reel


def fichier_carte(
    dossier: DossierDonnees, dossier_config: Path, agent: str, carte: Carte, chemin: str
) -> dict[str, Any]:
    """Contenu d'un fichier écrit par la carte (ADR 0060), pour l'aperçu en texte."""
    reel = resoudre_fichier_carte(dossier, dossier_config, agent, carte, chemin)
    taille = reel.stat().st_size
    with reel.open("rb") as f:
        brut = f.read(TAILLE_FICHIER_MAX)
    binaire = b"\x00" in brut
    return {
        "chemin": chemin, "taille": taille, "tronque": taille > TAILLE_FICHIER_MAX,
        "binaire": binaire, "contenu": "" if binaire else brut.decode("utf-8", "replace"),
    }  # fmt: skip


def livrables_cartes(
    dossier: DossierDonnees, agent: str, ids: list[str], longueur: int = 600
) -> dict[str, str]:
    """Extrait du livrable de la dernière boucle close de chaque carte (vue kanban)."""
    if not ids:
        return {}
    magasin = MagasinObjets(dossier.objets)
    livrables: dict[str, str] = {}
    with _lecture(dossier.agent_db(agent)) as cnx:
        marques = ",".join("?" * len(ids))
        for id_carte, id_boucle, recu in _requete(
            cnx,
            f"SELECT carte_id, id, recu FROM boucle WHERE carte_id IN ({marques}) "
            "AND recu IS NOT NULL ORDER BY debut",
            ids,
        ):
            try:
                donnees = json.loads(magasin.lire(recu))
            except (OSError, ValueError, KeyError):
                continue
            texte = str(donnees.get("resultat") or "") if isinstance(donnees, dict) else ""
            if not texte:
                texte = _livrable_des_tours(_tours_boucle(cnx, magasin, id_boucle))
            if texte:  # la plus récente l'emporte (tri par début)
                livrables[id_carte] = (
                    texte if len(texte) <= longueur else texte[:longueur].rstrip() + " …"
                )
    return livrables


#: Longueur (caractères) d'un message de tour servi à l'interface.
LONGUEUR_MESSAGE_TOUR = 8000


def _tours_boucle(
    cnx: sqlite3.Connection | None, magasin: MagasinObjets, id_boucle: str
) -> list[dict[str, Any]]:
    """Historique des tours d'une boucle : réponses du modèle, appels et résultats d'outils."""
    tours: list[dict[str, Any]] = []
    for rang, empreinte in _requete(
        cnx, "SELECT rang, messages FROM tour WHERE boucle_id = ? ORDER BY rang", (id_boucle,)
    ):
        messages: list[dict[str, Any]] = []
        if empreinte:
            try:
                bruts = json.loads(magasin.lire(empreinte))
            except (OSError, ValueError, KeyError):
                bruts = []
            for m in bruts if isinstance(bruts, list) else []:
                if not isinstance(m, dict):
                    continue
                contenu = m.get("contenu")
                texte = (
                    contenu if isinstance(contenu, str) else json.dumps(contenu, ensure_ascii=False)
                )
                if len(texte) > LONGUEUR_MESSAGE_TOUR:
                    reste = len(texte) - LONGUEUR_MESSAGE_TOUR
                    texte = texte[:LONGUEUR_MESSAGE_TOUR] + f"\n[… {reste} caractères tronqués]"
                messages.append({
                    "role": str(m.get("role", "")),
                    "contenu": texte,
                    "appels_outils": [
                        {"nom": a.get("nom"), "arguments": a.get("arguments")}
                        for a in m.get("appels_outils") or [] if isinstance(a, dict)
                    ],
                })  # fmt: skip
        tours.append({"rang": rang, "messages": messages})
    return tours


def _livrable_des_tours(tours: list[dict[str, Any]]) -> str:
    """Dernière réponse du modèle sans appel d'outil : la réponse finale de la boucle."""
    for tour in reversed(tours):
        for m in reversed(tour["messages"]):
            if m["role"] == "assistant" and not m["appels_outils"] and m["contenu"].strip():
                return str(m["contenu"])
    return ""


# --- Inter-agents (EF-VIS-10) -----------------------------------------------------------


def vue_inter_agents(commun: Path, filtres: Filtres) -> dict[str, Any]:
    """Qui écrit à qui (volume par paire), fils actifs, derniers messages du forum."""
    depuis = _horodatage(filtres.debut)
    with _lecture(commun) as cnx:
        messages = _requete(
            cnx,
            "SELECT auteur, destinataires, espace, canal, fil, cree_le, contenu, type "
            "FROM message WHERE cree_le >= ? ORDER BY cree_le DESC LIMIT 2000",
            (depuis,),
        )
    paires: Counter[tuple[str, str]] = Counter()
    fils: dict[str, dict[str, Any]] = {}
    forum: list[dict[str, Any]] = []
    for auteur, destinataires, espace, canal, fil, cree, contenu, type_ in messages:
        try:
            cibles = json.loads(destinataires or "[]")
            if not isinstance(cibles, list):
                cibles = []
        except ValueError:
            cibles = []
        if filtres.agent and filtres.agent != auteur and filtres.agent not in cibles:
            continue
        if espace == "forum" or not cibles:
            cibles = [f"#{canal}"]
        for cible in cibles:
            paires[(auteur, str(cible))] += 1
        f = fils.setdefault(fil, {"fil": fil, "canal": canal, "espace": espace, "messages": 0,
                                  "dernier": _iso(cree), "participants": set()})  # fmt: skip
        f["messages"] += 1
        f["participants"].add(auteur)
        if espace == "forum" and len(forum) < 30:
            forum.append({"auteur": auteur, "canal": canal, "instant": _iso(cree),
                          "type": type_, "extrait": str(contenu)[:280]})  # fmt: skip
    return {
        "liens": [
            {"de": de, "vers": vers, "messages": n}
            for (de, vers), n in sorted(paires.items(), key=lambda x: -x[1])
        ],
        "fils": [
            {**f, "participants": sorted(f["participants"])}
            for f in sorted(fils.values(), key=lambda f: f["dernier"] or "", reverse=True)[:20]
        ],
        "forum": forum,
    }
