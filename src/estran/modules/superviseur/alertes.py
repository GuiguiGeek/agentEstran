"""Assemblage des alertes dans le superviseur (lot 5, ADR 0035).

Les sondes lisent ce que le superviseur sait déjà : l'état de ses agents, les agrégats par
minute de ``telemetrie.db``, le dernier relevé de la machine et les approbations ouvertes de
``commun.db``. ``alertes.yaml`` est relu quand il change.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from estran.core.alertes import ConfigAlertes, Envoi, MoteurAlertes, charger_alertes
from estran.interfaces.stockage import RegistreApprobations
from estran.interfaces.systeme import MesureMachine
from estran.interfaces.types import DemandeApprobation
from estran.modules.controle import RegistreAlertesSQLite
from estran.modules.telemetrie import ReleveurMachine

__all__ = ["SondesSuperviseur", "assembler_alertes", "taux_erreurs"]


def taux_erreurs(chemin: Path, depuis: datetime) -> list[tuple[str, int, int]]:
    """``(agent, spans, spans en erreur)`` des agrégats par minute depuis ``depuis``."""
    if not chemin.is_file():
        return []
    borne = depuis.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    with closing(sqlite3.connect(f"{chemin.resolve().as_uri()}?mode=ro", uri=True)) as cnx:
        try:
            lignes = cnx.execute(
                "SELECT agent, SUM(nombre), SUM(CASE WHEN statut = 'erreur' THEN nombre "
                "ELSE 0 END) FROM metrique WHERE periode = 'minute' AND debut >= ? "
                "GROUP BY agent",
                (borne,),
            ).fetchall()
        except sqlite3.Error:
            return []
    return [(str(a or ""), int(t or 0), int(e or 0)) for a, t, e in lignes]


class SondesSuperviseur:
    def __init__(
        self,
        etats_agents: Callable[[], Mapping[str, Mapping[str, Any]]],
        telemetrie: Path,
        approbations: RegistreApprobations,
        releveur: ReleveurMachine | None,
        echec_sauvegarde: Path | None = None,
    ) -> None:
        self._etats = etats_agents
        self._echec_sauvegarde = echec_sauvegarde
        self._telemetrie = telemetrie
        self._approbations = approbations
        self._releveur = releveur

    def etats_agents(self) -> Mapping[str, Mapping[str, Any]]:
        return self._etats()

    def taux_erreurs(self, depuis: datetime) -> list[tuple[str, int, int]]:
        return taux_erreurs(self._telemetrie, depuis)

    def machine(self) -> MesureMachine | None:
        return self._releveur.derniere if self._releveur is not None else None

    async def approbations_en_attente(self) -> list[DemandeApprobation]:
        return await self._approbations.en_attente()

    def echec_sauvegarde(self) -> Mapping[str, Any] | None:
        """Contenu de ``sauvegardes/dernier_echec.json`` (écrit par ``PointsSauvegarde``)."""
        if self._echec_sauvegarde is None:
            return None
        try:
            echec = json.loads(self._echec_sauvegarde.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return echec if isinstance(echec, dict) else None


def _signature(chemin: Path) -> tuple[int, int] | None:
    try:
        infos = chemin.stat()
    except OSError:
        return None
    return (infos.st_mtime_ns, infos.st_size)


def assembler_alertes(
    fichier: Path,
    commun: Path,
    sondes: SondesSuperviseur,
    envoyer: Envoi | None,
    *,
    config: ConfigAlertes | None = None,
) -> tuple[MoteurAlertes, RegistreAlertesSQLite]:
    """Moteur d'alertes relu à chaud ; ``config`` : celle déjà validée au démarrage."""
    signature: list[tuple[int, int] | None] = [_signature(fichier)]

    def recharger() -> ConfigAlertes | None:
        actuelle = _signature(fichier)
        if actuelle == signature[0]:
            return None
        signature[0] = actuelle
        return charger_alertes(fichier)  # une erreur garde l'ancienne configuration

    registre = RegistreAlertesSQLite(commun)
    moteur = MoteurAlertes(
        config if config is not None else ConfigAlertes(), registre, sondes,
        envoyer=envoyer, recharger=recharger,
    )  # fmt: skip
    return moteur, registre
