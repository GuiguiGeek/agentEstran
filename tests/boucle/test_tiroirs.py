"""Tiroirs d'outils chargés à la demande (issue #134, ADR 0091)."""

from __future__ import annotations

import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel
from estran.core.config import ConfigBoucle
from estran.core.tiroirs import NOYAU, OUTIL_OUVRIR_TIROIR, repartir, tiroir_de
from estran.interfaces.types import MessageModele, Niveau, StatutBoucle

sys.path.insert(0, str(Path(__file__).parent))
from test_boucle import (
    AGENT,
    Banc,
    Crash,
    FauxModele,
    FauxOutil,
    Horloge,
    appel,
    finale,
    outils,
    run,
)

from estran.persistance import DossierDonnees, initialiser


@pytest.fixture
def banc(tmp_path: Path) -> Iterator[Banc]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    b = Banc(dossier, Horloge())
    yield b
    for objet in b.ouverts:
        objet.fermer()


@dataclass
class ModeleQuiVoit(FauxModele):
    """Garde aussi les noms des outils présentés à chaque appel."""

    vus: list[list[str]] = field(default_factory=list)

    async def generer_pour_niveau(
        self, niveau: Niveau, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.vus.append([d["function"]["name"] for d in outils])
        return await super().generer_pour_niveau(niveau, messages, outils, parametres, agent)


class PolitiqueSansWeb:
    __contrats_implementes__ = {"PolitiqueApprobation": "0.2.0"}  # noqa: RUF012

    async def evaluer(self, action: dict[str, Any], contexte: dict[str, Any]) -> Any:
        from estran.core.boucle import PolitiqueParDefaut

        return await PolitiqueParDefaut().evaluer(action, contexte)

    def outil_permis(self, outil: str, agent: str, projet: str | None) -> bool:
        return outil not in ("chercher_web", "lire_page")


def ouvrir(tiroir: str) -> dict[str, Any]:
    return {"id": f"ouvrir-{tiroir}", "nom": OUTIL_OUVRIR_TIROIR, "arguments": {"nom": tiroir}}


def _outils() -> list[FauxOutil]:
    return [FauxOutil("lire_fichier"), FauxOutil("chercher_web"), FauxOutil("lire_page"),
            FauxOutil("git_etat")]  # fmt: skip


def test_repartition_par_tiroir() -> None:
    assert tiroir_de("lire_fichier", {}) == NOYAU
    assert tiroir_de("chercher_web", {}) == "web"
    assert tiroir_de("mcp_notion_chercher", {"origine": "mcp:notion"}) == "mcp:notion"
    assert tiroir_de("plugin", {"tiroir": "compta"}) == "compta"
    descriptions = {"lire_fichier": {}, "chercher_web": {}, "git_etat": {}}
    assert repartir(descriptions, lambda n: n != "git_etat") == {
        NOYAU: ["lire_fichier"], "web": ["chercher_web"],
    }  # fmt: skip


def test_noyau_d_abord_puis_tiroir_ouvert(banc: Banc) -> None:
    web = _outils()
    modele = ModeleQuiVoit([
        outils(ouvrir("web")),
        outils(appel("chercher_web", q="marées")),
        finale(),
    ])  # fmt: skip
    banc.carte()

    resultat = run(banc.boucle(modele, outils=web).executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert modele.vus[0] == ["lire_fichier", OUTIL_OUVRIR_TIROIR]
    assert modele.vus[1] == ["chercher_web", "lire_fichier", "lire_page", OUTIL_OUVRIR_TIROIR]
    assert "Tiroir « web » ouvert" in str(modele.recus[1][-1].contenu)
    assert len(web[1].executions) == 1


def test_mode_plat_garde_tous_les_outils(banc: Banc) -> None:
    modele = ModeleQuiVoit([finale()])
    banc.carte()
    config = ConfigBoucle(bail_s=60, outils_par_tiroirs=False)
    run(banc.boucle(modele, outils=_outils(), config=config).executer_une_carte())
    assert modele.vus[0] == ["chercher_web", "git_etat", "lire_fichier", "lire_page"]


def test_tiroir_interdit_par_la_politique(banc: Banc) -> None:
    modele = ModeleQuiVoit([outils(ouvrir("web")), finale()])
    banc.carte()
    boucle = banc.boucle(modele, outils=_outils(), politique=PolitiqueSansWeb())
    run(boucle.executer_une_carte())
    description = str(modele.recus[0])  # le tiroir web n'est même pas proposé
    assert "chercher_web" not in description
    assert modele.vus[0] == ["lire_fichier", OUTIL_OUVRIR_TIROIR]
    reponse = str(modele.recus[1][-1].contenu)
    assert "non autorisé" in reponse and "git" in reponse
    assert modele.vus[1] == ["lire_fichier", OUTIL_OUVRIR_TIROIR]


def test_outil_d_un_tiroir_ferme_appele_quand_meme(banc: Banc) -> None:
    web = _outils()
    modele = ModeleQuiVoit([outils(appel("git_etat")), finale()])
    banc.carte()
    run(banc.boucle(modele, outils=web).executer_une_carte())
    assert len(web[3].executions) == 1  # la politique a jugé l'appel, il a eu lieu
    assert "git_etat" in modele.vus[1]  # et son tiroir est resté ouvert


def test_tiroirs_ouverts_survivent_a_un_redemarrage(banc: Banc) -> None:
    modele = ModeleQuiVoit([outils(ouvrir("git")), Crash()])
    banc.carte()
    with pytest.raises(Crash):
        run(banc.boucle(modele, outils=_outils()).executer_une_carte())
    banc.crash()
    reprise = ModeleQuiVoit([finale()])
    run(banc.boucle(reprise, outils=_outils()).executer_une_carte())
    assert "git_etat" in reprise.vus[0]
