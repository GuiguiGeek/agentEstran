"""Routes de débogage de l'API locale (ADR 0054).

- ``GET /api/debogage/entrees`` : journaux de tous les processus (table ``journal`` de
  ``telemetrie.db``), filtrables par niveau, composant, processus, agent, carte, trace, texte
  et période ; ``spans=true`` mêle les spans à la chronologie (erreur = ERROR, annulé =
  WARNING, réussi = DEBUG). Pagination par ``avant`` (instant de la dernière ligne reçue),
  suivi en direct par ``apres``.
- ``GET /api/debogage/resume`` : nombre d'entrées par niveau sur la période, composants,
  processus et agents connus (listes des filtres).
- ``GET|PUT|DELETE /api/debogage/niveaux`` : niveaux en vigueur, changés à chaud et pour
  une durée limitée (``<données>/journaux/niveaux.json``, relu par chaque processus).
- ``GET /api/debogage/fichiers`` et ``/fichiers/{nom}`` : fichiers de ``journaux/``, dont
  ceux de l'application de bureau (Tauri et sortie brute du cœur), lus par la fin.
- ``GET /api/debogage/export`` : les entrées filtrées en JSON Lines, à joindre à un rapport.
- ``POST /api/debogage/client`` : erreurs JavaScript de l'interface, versées au journal
  (``estran.interface.client``) pour retrouver l'origine d'un écran vide.

Tout se lit en ``mode=ro`` ; rien n'est exposé hors session (contrôle d'accès commun).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from estran.api.donnees import ContexteApi
from estran.core.config import NIVEAUX_JOURNAL, ConfigJournal, charger_config
from estran.interfaces.erreurs import ErreurConfiguration
from estran.modules.telemetrie.journal import (
    DOSSIER_JOURNAUX,
    NIVEAUX_TIERS,
    TRACE,
    ecrire_surcharge,
    lire_surcharges,
    niveau_numerique,
    retirer_surcharge,
)

__all__ = ["Filtres", "ajouter_routes_debogage", "instant_stockage", "lire_entrees"]

FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
LIMITE_MAX = 2000
EXPORT_MAX = 50_000
LIGNES_FICHIER_MAX = 5000
#: Erreurs de l'interface acceptées par minute (une boucle d'erreurs ne remplit pas la base).
RAPPORTS_CLIENT_PAR_MINUTE = 30
NIVEAU_SPAN = {"erreur": logging.ERROR, "annule": logging.WARNING}
journal_api = logging.getLogger("estran.api")
journal_client = logging.getLogger("estran.interface.client")


@dataclass(frozen=True)
class Filtres:
    """Filtres de la vue de débogage ; tous facultatifs."""

    niveau_min: int = 0
    niveaux: tuple[int, ...] = ()
    composants: tuple[str, ...] = ()
    processus: str | None = None
    agent: str | None = None
    carte: str | None = None
    trace: str | None = None
    texte: str | None = None
    depuis: str | None = None
    jusqua: str | None = None
    avant: str | None = None
    apres: str | None = None
    spans: bool = False
    limite: int = 200


def instant_stockage(valeur: str | None) -> str | None:
    """ISO 8601 quelconque → format de stockage (UTC, microsecondes, ``Z``)."""
    if not valeur:
        return None
    try:
        moment = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"Date illisible : {valeur!r} (attendu : ISO 8601).") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime(FORMAT)


def _iso(stocke: str) -> str:
    try:
        return datetime.strptime(stocke, FORMAT).replace(tzinfo=UTC).isoformat()
    except ValueError:
        return stocke


def _like(texte: str) -> str:
    return "%" + texte.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@dataclass
class _Requete:
    clauses: list[str]
    parametres: list[Any]

    def ajouter(self, clause: str, *valeurs: Any) -> None:
        self.clauses.append(clause)
        self.parametres.extend(valeurs)

    @property
    def where(self) -> str:
        return f"WHERE {' AND '.join(self.clauses)}" if self.clauses else ""


def _requete_journal(f: Filtres) -> _Requete:
    r = _Requete([], [])
    if f.niveaux:
        r.ajouter(f"niveau IN ({', '.join('?' * len(f.niveaux))})", *f.niveaux)
    elif f.niveau_min:
        r.ajouter("niveau >= ?", f.niveau_min)
    if f.composants:
        ou = " OR ".join("(composant = ? OR composant LIKE ? ESCAPE '\\')" for _ in f.composants)
        valeurs: list[Any] = []
        for c in f.composants:
            valeurs += [c, c.replace("_", "\\_").replace("%", "\\%") + ".%"]
        r.ajouter(f"({ou})", *valeurs)
    if f.processus:
        r.ajouter("processus = ?", f.processus)
    if f.agent:
        r.ajouter("agent = ?", f.agent)
    if f.carte:
        r.ajouter("carte = ?", f.carte)
    if f.trace:
        r.ajouter("id_trace = ?", f.trace)
    if f.texte:
        motif = _like(f.texte)
        r.ajouter(
            "(message LIKE ? ESCAPE '\\' OR exception LIKE ? ESCAPE '\\' "
            "OR attributs LIKE ? ESCAPE '\\' OR composant LIKE ? ESCAPE '\\')",
            motif, motif, motif, motif,
        )  # fmt: skip
    for clause, valeur in (
        ("instant >= ?", f.depuis), ("instant <= ?", f.jusqua),
        ("instant < ?", f.avant), ("instant > ?", f.apres),
    ):  # fmt: skip
        if valeur:
            r.ajouter(clause, valeur)
    return r


def _requete_spans(f: Filtres) -> _Requete | None:
    """Mêmes filtres sur la table ``span`` ; ``None`` si aucun span ne peut correspondre."""
    niveaux_possibles = {logging.ERROR, logging.WARNING, logging.DEBUG}
    if f.niveaux:
        voulus = niveaux_possibles & set(f.niveaux)
    else:
        voulus = {n for n in niveaux_possibles if n >= f.niveau_min}
    if not voulus or f.processus:
        return None
    r = _Requete([], [])
    statuts = []
    if logging.ERROR in voulus:
        statuts.append("erreur")
    if logging.WARNING in voulus:
        statuts.append("annule")
    if logging.DEBUG in voulus:
        statuts.append("ok")
    if len(statuts) < 3:
        r.ajouter(f"statut IN ({', '.join('?' * len(statuts))})", *statuts)
    if f.composants:
        modules = [c.removeprefix("span.") for c in f.composants]
        r.ajouter(f"module IN ({', '.join('?' * len(modules))})", *modules)
    if f.agent:
        r.ajouter("agent = ?", f.agent)
    if f.carte:
        r.ajouter("carte = ?", f.carte)
    if f.trace:
        r.ajouter("id_trace = ?", f.trace)
    if f.texte:
        motif = _like(f.texte)
        r.ajouter("(nom LIKE ? ESCAPE '\\' OR attributs LIKE ? ESCAPE '\\')", motif, motif)
    for clause, valeur in (
        ("debut >= ?", f.depuis), ("debut <= ?", f.jusqua),
        ("debut < ?", f.avant), ("debut > ?", f.apres),
    ):  # fmt: skip
        if valeur:
            r.ajouter(clause, valeur)
    return r


def _connexion(chemin: Path) -> sqlite3.Connection | None:
    if not chemin.is_file():
        return None
    return sqlite3.connect(f"file:{chemin.as_posix()}?mode=ro", uri=True, timeout=5)


def _json(texte: str | None) -> dict[str, Any]:
    try:
        valeur = json.loads(texte or "{}")
    except ValueError:
        return {}
    return valeur if isinstance(valeur, dict) else {}


def _entree_journal(ligne: tuple[Any, ...]) -> dict[str, Any]:
    (id_, instant, niveau, nom_niveau, composant, processus, pid, agent, projet, carte,
     id_trace, id_span, message, exception, source, attributs) = ligne  # fmt: skip
    return {
        "id": f"j{id_}",
        "type": "journal",
        "instant": _iso(instant),
        "niveau": niveau,
        "nom_niveau": nom_niveau,
        "composant": composant,
        "processus": processus,
        "pid": pid,
        "agent": agent,
        "projet": projet,
        "carte": carte,
        "id_trace": id_trace,
        "id_span": id_span,
        "message": message,
        "exception": exception,
        "source": source,
        "attributs": _json(attributs),
    }


def _entree_span(ligne: tuple[Any, ...]) -> dict[str, Any]:
    (id_span, id_trace, id_parent, module, nom, debut, duree, statut, agent, projet, carte,
     attributs) = ligne  # fmt: skip
    niveau = NIVEAU_SPAN.get(statut, logging.DEBUG)
    attrs = _json(attributs)
    message = nom + (f" ({round(duree)} ms)" if duree is not None else "")
    if statut == "erreur" and attrs.get("erreur.message"):
        message += f" : {attrs.get('erreur.type', 'Erreur')} : {attrs['erreur.message']}"
    return {
        "id": f"s{id_span}",
        "type": "span",
        "instant": _iso(debut),
        "niveau": niveau,
        "nom_niveau": logging.getLevelName(niveau),
        "composant": f"span.{module}",
        "processus": None,
        "pid": None,
        "agent": agent,
        "projet": projet,
        "carte": carte,
        "id_trace": id_trace,
        "id_span": id_span,
        "id_parent": id_parent,
        "statut": statut,
        "duree_ms": duree,
        "message": message,
        "exception": None,
        "source": None,
        "attributs": attrs,
    }


COLONNES_JOURNAL = (
    "id, instant, niveau, nom_niveau, composant, processus, pid, agent, projet, carte, "
    "id_trace, id_span, message, exception, source, attributs"
)
COLONNES_SPAN = (
    "id_span, id_trace, id_parent, module, nom, debut, duree_ms, statut, agent, projet, "
    "carte, attributs"
)


def lire_entrees(telemetrie: Path, f: Filtres) -> list[dict[str, Any]]:
    """Entrées les plus récentes d'abord (ou les plus anciennes d'abord avec ``apres``)."""
    cnx = _connexion(telemetrie)
    if cnx is None:
        return []
    ordre = "ASC" if f.apres and not f.avant else "DESC"
    limite = max(1, min(f.limite, EXPORT_MAX))
    entrees: list[dict[str, Any]] = []
    with closing(cnx):
        r = _requete_journal(f)
        try:
            lignes = cnx.execute(
                f"SELECT {COLONNES_JOURNAL} FROM journal {r.where} "
                f"ORDER BY instant {ordre}, id {ordre} LIMIT ?",
                [*r.parametres, limite],
            ).fetchall()
            entrees += [_entree_journal(ligne) for ligne in lignes]
        except sqlite3.Error:
            pass  # table absente : base pas encore migrée
        rs = _requete_spans(f) if f.spans else None
        if rs is not None:
            try:
                lignes = cnx.execute(
                    f"SELECT {COLONNES_SPAN} FROM span {rs.where} "
                    f"ORDER BY debut {ordre}, id_span {ordre} LIMIT ?",
                    [*rs.parametres, limite],
                ).fetchall()
                entrees += [_entree_span(ligne) for ligne in lignes]
            except sqlite3.Error:
                pass
    entrees.sort(key=lambda e: (e["instant"] or "", e["id"]), reverse=ordre == "DESC")
    return entrees[:limite]


def resume(telemetrie: Path, depuis: str | None) -> dict[str, Any]:
    """Comptes par niveau depuis ``depuis`` et valeurs connues pour les listes de filtres."""
    vide: dict[str, Any] = {
        "par_niveau": {n: 0 for n in NIVEAUX_JOURNAL},
        "composants": [], "processus": [], "agents": [], "modules_spans": [],
        "plus_ancienne": None,
    }  # fmt: skip
    cnx = _connexion(telemetrie)
    if cnx is None:
        return vide
    with closing(cnx):
        try:
            clause, params = ("WHERE instant >= ?", [depuis]) if depuis else ("", [])
            for nom, nombre in cnx.execute(
                f"SELECT nom_niveau, COUNT(*) FROM journal {clause} GROUP BY nom_niveau", params
            ):
                vide["par_niveau"][nom] = vide["par_niveau"].get(nom, 0) + nombre
            vide["composants"] = [
                c for (c,) in cnx.execute("SELECT DISTINCT composant FROM journal ORDER BY 1")
            ]
            vide["processus"] = [
                p for (p,) in cnx.execute("SELECT DISTINCT processus FROM journal ORDER BY 1")
            ]
            vide["agents"] = [
                a
                for (a,) in cnx.execute(
                    "SELECT DISTINCT agent FROM journal WHERE agent IS NOT NULL ORDER BY 1"
                )
            ]
            (ancienne,) = cnx.execute("SELECT MIN(instant) FROM journal").fetchone()
            vide["plus_ancienne"] = _iso(ancienne) if ancienne else None
        except sqlite3.Error:
            pass
        with suppress(sqlite3.Error):
            vide["modules_spans"] = [
                m for (m,) in cnx.execute("SELECT DISTINCT module FROM span ORDER BY 1")
            ]
    return vide


# --- Fichiers ------------------------------------------------------------------------------

_NOM_FICHIER = re.compile(r"^[A-Za-z0-9_.-]+\.log(\.\d+)?$")


def fichiers_journaux(racine: Path) -> list[dict[str, Any]]:
    """Fichiers de ``journaux/`` : un par processus, plus ``bureau.log`` (Tauri) et
    ``coeur-sortie.log`` (sortie brute du cœur lancé par l'application de bureau)."""
    dossier = racine / DOSSIER_JOURNAUX
    resultat = []
    candidats = sorted(dossier.glob("*.log*")) if dossier.is_dir() else []
    for chemin in candidats:
        if not _NOM_FICHIER.match(chemin.name) or not chemin.is_file():
            continue
        etat = chemin.stat()
        resultat.append(
            {
                "nom": chemin.name,
                "taille": etat.st_size,
                "modifie_le": datetime.fromtimestamp(etat.st_mtime, UTC).isoformat(),
            }
        )
    return resultat


def lire_fichier(racine: Path, nom: str, lignes: int, texte: str | None) -> dict[str, Any]:
    if not _NOM_FICHIER.match(nom):
        raise HTTPException(404, f"Fichier de journal inconnu : {nom}")
    chemin = racine / DOSSIER_JOURNAUX / nom
    if not chemin.is_file():
        raise HTTPException(404, f"Fichier de journal inconnu : {nom}")
    lignes = max(1, min(lignes, LIGNES_FICHIER_MAX))
    taille = chemin.stat().st_size
    # On ne lit que la fin : au plus ~400 octets par ligne demandée, 4 Mo au plus.
    a_lire = min(taille, max(64_000, lignes * 400), 4_000_000)
    with chemin.open("rb") as fichier:
        fichier.seek(taille - a_lire)
        brut = fichier.read().decode("utf-8", errors="replace")
    toutes = brut.splitlines()
    if a_lire < taille and toutes:
        toutes = toutes[1:]  # première ligne sans doute coupée
    if texte:
        bas = texte.lower()
        toutes = [ligne for ligne in toutes if bas in ligne.lower()]
    return {"nom": nom, "taille": taille, "tronque": a_lire < taille, "lignes": toutes[-lignes:]}


# --- Niveaux -------------------------------------------------------------------------------


def config_journal(dossier_config: Path) -> ConfigJournal:
    try:
        return charger_config(dossier_config / "estran.yaml").journal
    except (ErreurConfiguration, OSError):
        return ConfigJournal()


def etat_niveaux(racine: Path, config: ConfigJournal) -> dict[str, Any]:
    return {
        "niveaux_disponibles": list(NIVEAUX_JOURNAL),
        "global": config.niveau.value,
        "configuration": {nom: n.value for nom, n in config.niveaux.items()},
        "tiers": dict(NIVEAUX_TIERS),
        "surcharges": [s.vers_dict() for s in lire_surcharges(racine)],
        "duree_surcharge_min": config.duree_surcharge_min,
    }


class ChangementNiveau(BaseModel):
    #: Nom du journal (préfixe) ; vide ou ``*`` : niveau global.
    composant: str = Field(default="", max_length=128)
    niveau: str = Field(max_length=16)
    #: Minutes avant retour à la configuration ; ``0`` : sans limite ; absent : défaut.
    duree_min: int | None = Field(default=None, ge=0, le=10_080)


class RapportClient(BaseModel):
    message: str = Field(max_length=4000)
    pile: str | None = Field(default=None, max_length=20_000)
    page: str | None = Field(default=None, max_length=500)
    source: str | None = Field(default=None, max_length=500)
    niveau: str = Field(default="ERROR", max_length=16)


# --- Routes --------------------------------------------------------------------------------

Liste = Annotated[list[str] | None, Query()]


def ajouter_routes_debogage(app: FastAPI, contexte: ContexteApi) -> None:
    """Routes ``/api/debogage/*`` et journal des requêtes en échec (ADR 0054)."""
    racine: Path = contexte.dossier.racine
    telemetrie: Path = contexte.dossier.telemetrie_db

    def dossier_config() -> Path:
        return contexte.dossier_config or contexte.fichier_interface.parent

    @app.middleware("http")
    async def journaliser_requetes(request: Request, suivant: Any) -> Response:
        debut = time.perf_counter()
        try:
            reponse: Response = await suivant(request)
        except Exception:
            journal_api.exception(
                "%s %s : erreur interne", request.method, request.url.path,
                extra={"http.methode": request.method, "http.chemin": request.url.path},
            )  # fmt: skip
            raise
        duree = (time.perf_counter() - debut) * 1000
        chemin = request.url.path
        extra = {
            "http.methode": request.method, "http.chemin": chemin,
            "http.statut": reponse.status_code, "duree_ms": round(duree, 1),
        }  # fmt: skip
        if chemin == "/api/flux" or not chemin.startswith("/api/"):
            pass
        elif reponse.status_code >= 500:
            journal_api.error(
                "%s %s → %s", request.method, chemin, reponse.status_code, extra=extra
            )
        elif reponse.status_code >= 400 and reponse.status_code not in (401, 404):
            journal_api.warning(
                "%s %s → %s", request.method, chemin, reponse.status_code, extra=extra
            )
        else:
            journal_api.log(
                TRACE if chemin.startswith("/api/debogage") else logging.DEBUG,
                "%s %s → %s (%.0f ms)", request.method, chemin, reponse.status_code, duree,
                extra=extra,
            )  # fmt: skip
        return reponse

    def filtres(
        niveau_min: str | None,
        niveaux: list[str] | None,
        composant: list[str] | None,
        processus: str | None,
        agent: str | None,
        carte: str | None,
        trace: str | None,
        texte: str | None,
        depuis: str | None,
        jusqua: str | None,
        avant: str | None,
        apres: str | None,
        spans: bool,
        limite: int,
    ) -> Filtres:
        composants = tuple(
            c.strip() for brut in composant or [] for c in brut.split(",") if c.strip()
        )
        try:
            liste_niveaux = tuple(
                niveau_numerique(n) for brut in niveaux or [] for n in brut.split(",") if n
            )
            minimum = niveau_numerique(niveau_min) if niveau_min else 0
            return Filtres(
                niveau_min=minimum, niveaux=liste_niveaux, composants=composants,
                processus=processus or None, agent=agent or None, carte=carte or None,
                trace=(trace or "").strip()[:64] or None,
                texte=(texte or "").strip()[:200] or None,
                depuis=instant_stockage(depuis), jusqua=instant_stockage(jusqua),
                avant=instant_stockage(avant), apres=instant_stockage(apres),
                spans=spans, limite=limite,
            )  # fmt: skip
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/api/debogage/entrees")
    async def entrees(
        niveau_min: str | None = None,
        niveaux: Liste = None,
        composant: Liste = None,
        processus: str | None = None,
        agent: str | None = None,
        carte: str | None = None,
        trace: str | None = None,
        texte: str | None = None,
        depuis: str | None = None,
        jusqua: str | None = None,
        avant: str | None = None,
        apres: str | None = None,
        spans: bool = False,
        limite: Annotated[int, Query(ge=1, le=LIMITE_MAX)] = 200,
    ) -> dict[str, Any]:
        f = filtres(niveau_min, niveaux, composant, processus, agent, carte, trace, texte,
                    depuis, jusqua, avant, apres, spans, limite)  # fmt: skip
        liste = await asyncio.to_thread(lire_entrees, telemetrie, f)
        return {"entrees": liste, "complet": len(liste) < f.limite}

    @app.get("/api/debogage/export")
    async def exporter(
        niveau_min: str | None = None,
        niveaux: Liste = None,
        composant: Liste = None,
        processus: str | None = None,
        agent: str | None = None,
        carte: str | None = None,
        trace: str | None = None,
        texte: str | None = None,
        depuis: str | None = None,
        jusqua: str | None = None,
        spans: bool = False,
        limite: Annotated[int, Query(ge=1, le=EXPORT_MAX)] = 10_000,
    ) -> StreamingResponse:
        f = filtres(niveau_min, niveaux, composant, processus, agent, carte, trace, texte,
                    depuis, jusqua, None, None, spans, limite)  # fmt: skip
        liste = await asyncio.to_thread(lire_entrees, telemetrie, f)

        def lignes() -> Iterator[bytes]:
            for e in reversed(liste):  # ordre chronologique dans le fichier
                yield (json.dumps(e, ensure_ascii=False) + "\n").encode("utf-8")

        nom = f"estran-journal-{datetime.now(UTC):%Y%m%d-%H%M%S}.jsonl"
        return StreamingResponse(
            lignes(), media_type="application/x-ndjson",
            headers={"Content-Disposition": f'attachment; filename="{nom}"'},
        )  # fmt: skip

    @app.get("/api/debogage/resume")
    async def resume_(minutes: Annotated[int, Query(ge=1, le=60 * 24 * 365)] = 60) -> Any:
        depuis = (datetime.now(UTC) - timedelta(minutes=minutes)).strftime(FORMAT)
        return await asyncio.to_thread(resume, telemetrie, depuis)

    @app.get("/api/debogage/niveaux")
    async def niveaux_() -> dict[str, Any]:
        config = await asyncio.to_thread(config_journal, dossier_config())
        return etat_niveaux(racine, config)

    @app.put("/api/debogage/niveaux")
    async def changer_niveau(changement: ChangementNiveau) -> dict[str, Any]:
        config = await asyncio.to_thread(config_journal, dossier_config())
        duree = (
            config.duree_surcharge_min if changement.duree_min is None
            else changement.duree_min or None
        )  # fmt: skip
        try:
            s = ecrire_surcharge(racine, changement.composant, changement.niveau, duree)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        journal_api.info(
            "Niveau de journal de %s passé à %s%s", s.composant or "tous les composants",
            s.niveau, f" jusqu'à {s.expire_le:%H:%M} UTC" if s.expire_le else "",
        )  # fmt: skip
        return etat_niveaux(racine, config)

    @app.delete("/api/debogage/niveaux")
    async def retirer_niveau(composant: str | None = None) -> dict[str, Any]:
        retirer_surcharge(racine, composant)
        config = await asyncio.to_thread(config_journal, dossier_config())
        return etat_niveaux(racine, config)

    @app.get("/api/debogage/fichiers")
    async def fichiers() -> dict[str, Any]:
        return {"fichiers": await asyncio.to_thread(fichiers_journaux, racine)}

    @app.get("/api/debogage/fichiers/{nom}")
    async def fichier(
        nom: str,
        lignes: Annotated[int, Query(ge=1, le=LIGNES_FICHIER_MAX)] = 500,
        texte: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(lire_fichier, racine, nom, lignes, texte)

    compteur = {"minute": 0, "nombre": 0}

    @app.post("/api/debogage/client")
    async def rapport_client(rapport: RapportClient) -> dict[str, Any]:
        minute = int(time.time() // 60)
        if compteur["minute"] != minute:
            compteur.update(minute=minute, nombre=0)
        compteur["nombre"] += 1
        if compteur["nombre"] > RAPPORTS_CLIENT_PAR_MINUTE:
            return {"retenu": False}
        try:
            niveau = max(logging.WARNING, niveau_numerique(rapport.niveau))
        except ValueError:
            niveau = logging.ERROR
        journal_client.log(
            niveau, "%s", rapport.message,
            extra={"page": rapport.page, "source_js": rapport.source, "pile_js": rapport.pile},
        )  # fmt: skip
        return {"retenu": True}
