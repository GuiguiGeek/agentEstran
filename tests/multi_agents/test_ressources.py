"""Files des ressources partagées avec priorité et quota par agent (EF-AGT-04, ADR 0040)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Coroutine, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.cli import main
from estran.core.multi_agents import ConfigAgents
from estran.core.ressources import CPU, EMBEDDING, MODELE_LOCAL, Demande, choisir
from estran.interfaces.erreurs import ErreurConfiguration
from estran.modules.ressources import FileRessourcesSQLite
from estran.persistance import DossierDonnees, initialiser

T0 = datetime(2026, 12, 9, 16, 0, tzinfo=UTC)
RACINE = Path(__file__).resolve().parents[2]


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class Horloge:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> datetime:
        return self.t


def config(**profils: dict[str, Any]) -> ConfigAgents:
    return ConfigAgents.model_validate(
        {
            "ressources": {"embedding": {"capacite": 1, "bail_s": 10}, "cpu": {"capacite": 2}},
            "agents": profils,
        }
    )


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, [])
    return d


def test_regle_de_choix() -> None:
    d = [
        Demande("1", "a", 3, T0),
        Demande("2", "b", 1, T0 + timedelta(seconds=5)),
        Demande("3", "c", 1, T0 + timedelta(seconds=1)),
    ]
    assert choisir([], {}, {}) is None
    assert choisir(d, {}, {}).id == "3"  # priorité 1, la plus ancienne
    # « c » a dépassé son quota : les autres passent devant, même moins prioritaires.
    assert choisir(d, {"c": 600.0}, {"c": 300.0}).id == "2"
    assert choisir(d, {"c": 600, "b": 900}, {"c": 300, "b": 300}).id == "1"
    # Tous hors quota : la ressource sert quand même (jamais inutilisée).
    seul = [Demande("4", "c", 1, T0)]
    assert choisir(seul, {"c": 600.0}, {"c": 300.0}).id == "4"


def test_quota_sur_une_ressource_inconnue_refuse() -> None:
    with pytest.raises(ValueError, match="ressource inconnue"):
        ConfigAgents.model_validate({"agents": {"a": {"quotas": {"gpu": 60}}}})
    assert set(ConfigAgents().ressources) == {EMBEDDING, MODELE_LOCAL, CPU}


async def _tenir(
    files: FileRessourcesSQLite, ressource: str, agent: str, ordre: list[str],
    liberer: asyncio.Event,
) -> None:  # fmt: skip
    async with files.utiliser(ressource, agent):
        ordre.append(agent)
        await liberer.wait()


async def _jusqu_a(condition: Any, delai: float = 5.0) -> None:
    fin = asyncio.get_running_loop().time() + delai
    while not condition():
        assert asyncio.get_running_loop().time() < fin, "condition jamais atteinte"
        await asyncio.sleep(0.01)


def test_capacite_et_priorite(dossier: DossierDonnees) -> None:
    conf = config(haute={"priorite": 1}, basse={"priorite": 5})
    files = FileRessourcesSQLite(dossier.commun_db, lambda: conf, attente_s=0.01)

    async def scenario() -> list[str]:
        ordre: list[str] = []
        liberations = {n: asyncio.Event() for n in ("premier", "basse", "haute")}
        premier = asyncio.create_task(
            _tenir(files, EMBEDDING, "premier", ordre, liberations["premier"])
        )
        await _jusqu_a(lambda: ordre == ["premier"])
        basse = asyncio.create_task(_tenir(files, EMBEDDING, "basse", ordre, liberations["basse"]))
        await asyncio.sleep(0.05)
        haute = asyncio.create_task(_tenir(files, EMBEDDING, "haute", ordre, liberations["haute"]))
        await asyncio.sleep(0.05)
        assert ordre == ["premier"]  # capacité 1 : les autres attendent
        etat = {e.ressource: e for e in await files.etats()}[EMBEDDING]
        assert etat.accordes == ["premier"] and set(etat.en_attente) == {"basse", "haute"}
        liberations["premier"].set()
        await _jusqu_a(lambda: len(ordre) == 2)
        liberations["haute"].set()
        liberations["basse"].set()
        await asyncio.gather(premier, basse, haute)
        return ordre

    try:
        assert run(scenario()) == ["premier", "haute", "basse"]
    finally:
        files.fermer()


def test_capacite_deux_et_ressource_sans_file(dossier: DossierDonnees) -> None:
    files = FileRessourcesSQLite(dossier.commun_db, config, attente_s=0.01)

    async def scenario() -> list[str]:
        ordre: list[str] = []
        fin = asyncio.Event()
        taches = [asyncio.create_task(_tenir(files, CPU, n, ordre, fin)) for n in "abc"]
        await _jusqu_a(lambda: len(ordre) == 2)
        await asyncio.sleep(0.05)
        assert len(ordre) == 2
        fin.set()
        await asyncio.gather(*taches)
        async with files.utiliser("gpu", "a"):  # pas de file configurée : tout de suite
            ordre.append("gpu")
        return ordre

    try:
        assert len(run(scenario())) == 4
    finally:
        files.fermer()


def test_quota_par_agent(dossier: DossierDonnees) -> None:
    horloge = Horloge()
    conf = config(gourmand={"priorite": 1, "quotas": {"embedding": 60}}, sobre={"priorite": 5})
    files = FileRessourcesSQLite(dossier.commun_db, lambda: conf, attente_s=0.01, horloge=horloge)

    async def scenario() -> list[str]:
        async with files.utiliser(EMBEDDING, "gourmand"):
            horloge.t += timedelta(seconds=120)  # deux minutes d'usage : quota dépassé
        ordre: list[str] = []
        bloque = asyncio.Event()
        tient = asyncio.create_task(_tenir(files, EMBEDDING, "tiers", ordre, bloque))
        await _jusqu_a(lambda: ordre == ["tiers"])
        fin = asyncio.Event()
        fin.set()
        gourmand = asyncio.create_task(_tenir(files, EMBEDDING, "gourmand", ordre, fin))
        await asyncio.sleep(0.05)
        sobre = asyncio.create_task(_tenir(files, EMBEDDING, "sobre", ordre, fin))
        await asyncio.sleep(0.05)
        etat = {e.ressource: e for e in await files.etats()}[EMBEDDING]
        assert etat.usage_s["gourmand"] == pytest.approx(120)
        bloque.set()
        await asyncio.gather(tient, gourmand, sobre)
        return ordre

    try:
        # Plus prioritaire mais hors quota : « gourmand » passe après « sobre ».
        assert run(scenario()) == ["tiers", "sobre", "gourmand"]
    finally:
        files.fermer()


def test_jeton_d_un_processus_mort_ecarte(dossier: DossierDonnees) -> None:
    horloge = Horloge()
    files = FileRessourcesSQLite(dossier.commun_db, config, attente_s=0.01, horloge=horloge)

    async def scenario() -> bool:
        # Un jeton accordé que plus personne ne renouvelle (processus tué).
        jeton = await files._executer(files._demander, EMBEDDING, "mort", 3)
        assert await files._executer(files._tenter, jeton, EMBEDDING)
        attente = asyncio.create_task(files._executer(files._tenter, "x", EMBEDDING))
        with pytest.raises(RuntimeError):
            await attente
        horloge.t += timedelta(seconds=11)  # au-delà du bail de 10 s
        async with files.utiliser(EMBEDDING, "vivant"):
            return True

    try:
        assert run(asyncio.wait_for(scenario(), 5))
    finally:
        files.fermer()


def test_annulation_rend_le_jeton(dossier: DossierDonnees) -> None:
    files = FileRessourcesSQLite(dossier.commun_db, config, attente_s=0.01)

    async def scenario() -> list[str]:
        ordre: list[str] = []
        jamais = asyncio.Event()
        tache = asyncio.create_task(_tenir(files, EMBEDDING, "annule", ordre, jamais))
        await _jusqu_a(lambda: ordre == ["annule"])
        tache.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tache
        async with files.utiliser(EMBEDDING, "suivant"):
            ordre.append("suivant")
        return ordre

    try:
        assert run(asyncio.wait_for(scenario(), 5)) == ["annule", "suivant"]
    finally:
        files.fermer()


def test_file_embedding_passe_par_la_file(tmp_path: Path) -> None:
    from estran.modules.rag.file_embedding import FileEmbedding

    tours: list[str] = []

    @asynccontextmanager
    async def tour() -> AsyncIterator[None]:
        tours.append("pris")
        yield

    class Faux:
        dimension = 2
        identifiant_modele = "faux"

        async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[Any]:
            return [[0.0, 1.0] for _ in textes]

    file = FileEmbedding.pour_racine(Faux(), tmp_path, tour)  # type: ignore[arg-type]
    assert len(run(file.vectoriser(["a"] * 20))) == 20
    assert tours == ["pris", "pris"]  # deux lots de 16 au plus
    run(file.vectoriser(["q"], requete=True))
    assert len(tours) == 2  # une requête ne fait pas la queue


def test_modele_local_attend_son_tour() -> None:
    from estran.core.appel_modeles import AppelModeles
    from estran.core.registre_modeles import Fournisseur, charger_config_modeles
    from estran.interfaces.types import MessageModele, ReponseModele

    tours: list[str] = []

    @asynccontextmanager
    async def tour() -> AsyncIterator[None]:
        tours.append("pris")
        yield

    class Fournisseur_:
        def __init__(self, entree: Any) -> None:
            self.entree = entree

        async def generer(self, *args: Any, **kwargs: Any) -> ReponseModele:
            return ReponseModele(contenu="ok")

    config = charger_config_modeles(RACINE / "config/modeles.yaml", RACINE / "config/roles.yaml")
    appel = AppelModeles(config, Fournisseur_)  # type: ignore[arg-type]
    appel.tour = lambda e: tour() if e.fournisseur is Fournisseur.COMPATIBLE_OPENAI else None
    messages = [MessageModele(role="user", contenu="x")]
    locaux = [m for m in config.registre.modeles if m.fournisseur is Fournisseur.COMPATIBLE_OPENAI]
    distants = [
        m for m in config.registre.modeles if m.fournisseur is not Fournisseur.COMPATIBLE_OPENAI
    ]
    run(appel.generer_avec(distants[:1], messages))
    assert tours == []
    run(appel.generer_avec(locaux[:1], messages))
    assert tours == ["pris"]


def test_cli_ressources(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    options = ["--racine", str(tmp_path / "d"), "--agents", str(RACINE / "config/agents.yaml")]
    assert main(["agents", *options, "ressources"]) == 0
    sortie = capsys.readouterr().out
    assert "modele_local (capacité 1)" in sortie and "en attente aucun" in sortie


def test_config_livree_valide() -> None:
    from estran.core.multi_agents import charger_agents

    try:
        conf = charger_agents(RACINE / "config/agents.yaml")
    except ErreurConfiguration as exc:  # pragma: no cover
        pytest.fail(str(exc))
    assert conf.ressources[CPU].capacite == 2
