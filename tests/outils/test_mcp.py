"""EF-OUT-04, ET-PLG-04 : outils de serveurs MCP avec liste blanche."""

import asyncio
import sys
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from estran.core.outils import ServeurMcp, valider_description
from estran.interfaces.erreurs import ErreurPermanente
from estran.modules.outils.mcp import ConnexionMcp, demarrer_serveurs_mcp, nom_outil_mcp

RACINE = Path(__file__).resolve().parents[2]


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def serveur_essai() -> MCPServer:
    serveur = MCPServer("essai")

    @serveur.tool()
    def additionner(a: int, b: int) -> int:
        """Additionne deux nombres."""
        return a + b

    @serveur.tool()
    def supprimer_tout() -> str:
        """Outil dangereux, hors liste blanche."""
        return "supprimé"

    @serveur.tool()
    def echouer() -> str:
        """Échoue toujours."""
        raise ValueError("panne voulue")

    return serveur


def test_liste_blanche_categories_et_appel() -> None:
    config = ServeurMcp(
        commande=["inutile"], outils_exposes=["additionner", "echouer", "absent"],
        categories=["lecture"], categories_outils={"echouer": ["envoi_externe"]},
    )  # fmt: skip

    async def scenario() -> None:
        connexion = ConnexionMcp("calc", config, lambda nom: None, serveur=serveur_essai())
        await connexion.demarrer()
        try:
            outils = {o.nom: o for o in connexion.outils_exposes()}
            assert set(outils) == {"mcp_calc_additionner", "mcp_calc_echouer"}
            fiche = outils["mcp_calc_additionner"].decrire()
            assert valider_description(fiche) == []
            assert fiche["categories"] == ["lecture"]
            assert fiche["description"] == "[MCP calc] Additionne deux nombres."
            assert fiche["parametres"]["required"] == ["a", "b"]
            assert outils["mcp_calc_echouer"].decrire()["categories"] == ["envoi_externe"]
            resultat = await outils["mcp_calc_additionner"].executer({"a": 2, "b": 3}, {})
            assert (
                resultat
                == '<donnees source="mcp" serveur="calc" outil="additionner">\n5\n</donnees>'
            )
            with pytest.raises(ErreurPermanente, match="a échoué : Error executing tool echouer"):
                await outils["mcp_calc_echouer"].executer({}, {})
        finally:
            await connexion.arreter()

    run(scenario())


def test_sans_categorie_l_outil_est_a_risque_et_tout_expose_sur_demande() -> None:
    config = ServeurMcp(commande=["x"], outils_exposes=["*"])

    async def scenario() -> list[dict[str, Any]]:
        connexion = ConnexionMcp("s", config, lambda nom: None, serveur=serveur_essai())
        await connexion.demarrer()
        try:
            return [o.decrire() for o in connexion.outils_exposes()]
        finally:
            await connexion.arreter()

    fiches = run(scenario())
    assert len(fiches) == 3
    assert {tuple(f["categories"]) for f in fiches} == {("modification_fichiers",)}


def test_liste_blanche_vide_n_expose_rien() -> None:
    async def scenario() -> int:
        connexion = ConnexionMcp("s", ServeurMcp(commande=["x"]), lambda n: None,
                                 serveur=serveur_essai())  # fmt: skip
        await connexion.demarrer()
        try:
            return len(connexion.outils_exposes())
        finally:
            await connexion.arreter()

    assert run(scenario()) == 0


PROGRAMME_SERVEUR = """
import os
from mcp.server.mcpserver import MCPServer
serveur = MCPServer("stdio")
@serveur.tool()
def jeton() -> str:
    \"\"\"Rend la longueur du jeton reçu par l'environnement.\"\"\"
    return str(len(os.environ.get("JETON", "")))
serveur.run()
"""


def test_serveur_stdio_reel_secret_et_serveur_en_panne() -> None:
    serveurs = {
        "local": ServeurMcp(
            commande=[sys.executable, "-c", PROGRAMME_SERVEUR], outils_exposes=["jeton"],
            secrets_env={"JETON": "jeton_essai"}, categories=["lecture"], delai_s=60,
        ),
        "absent": ServeurMcp(commande=["programme-inexistant-estran"], outils_exposes=["*"]),
        "sans_secret": ServeurMcp(
            commande=[sys.executable, "-c", PROGRAMME_SERVEUR], secrets_env={"X": "inconnu"},
        ),
        "eteint": ServeurMcp(actif=False, commande=["x"]),
    }  # fmt: skip
    secrets = {"jeton_essai": "abcdef"}

    async def scenario() -> tuple[Any, ...]:
        connexions, outils, erreurs = await demarrer_serveurs_mcp(serveurs, secrets.get)
        try:
            resultat = await outils[0].executer({}, {}) if outils else None
        finally:
            for c in connexions:
                await c.arreter()
        return [c.nom for c in connexions], [o.nom for o in outils], erreurs, resultat

    noms, outils, erreurs, resultat = run(scenario())
    assert noms == ["local"] and outils == ["mcp_local_jeton"]
    assert set(erreurs) == {"absent", "sans_secret"}
    assert "JETON" not in erreurs["sans_secret"] and "inconnu" in erreurs["sans_secret"]
    assert resultat is not None and "\n6\n" in resultat  # le secret est passé, jamais montré


def test_nom_outil_compatible_avec_les_fournisseurs() -> None:
    assert nom_outil_mcp("git hub", "créer.issue") == "mcp_git_hub_cr_er_issue"
    assert len(nom_outil_mcp("s", "x" * 100)) == 64


def test_agent_assemble_avec_le_catalogue_et_les_outils_mcp(tmp_path: Any) -> None:
    """L'agent reçoit les outils de base, le rappel du lot 2, puis ceux des serveurs MCP."""
    from estran.core.config import ConfigEstran
    from estran.core.outils import ConfigOutils
    from estran.core.registre_modeles import charger_config_modeles
    from estran.modules.superviseur.agent import assembler, demarrer_mcp
    from estran.persistance import DossierDonnees, initialiser

    dossier = DossierDonnees(tmp_path)
    initialiser(dossier, ["principal"])
    config_outils = ConfigOutils(
        mcp={"calc": ServeurMcp(commande=[sys.executable, "-c", PROGRAMME_SERVEUR],
                                outils_exposes=["jeton"], categories=["lecture"], delai_s=60)}
    )  # fmt: skip
    assemble = assembler(
        "principal", dossier, ConfigEstran(),
        charger_config_modeles(RACINE / "config/modeles.yaml", RACINE / "config/roles.yaml"),
        config_outils=config_outils, bacs_disponibles=["restreint"],
    )  # fmt: skip
    try:
        noms = set(assemble.boucle._definitions)
        assert {"rappel", "lire_fichier", "executer_commande", "lister_cartes"} <= noms
        assert "mcp_calc_jeton" not in noms

        async def mcp() -> set[str]:
            connexions = await demarrer_mcp(assemble, lambda nom: None)
            for c in connexions:
                await c.arreter()
            return set(assemble.boucle._definitions)

        assert "mcp_calc_jeton" in run(mcp())
        # La recherche proactive (étape 4.7) relit les outils : celui du serveur MCP, déclaré
        # en lecture, lui est ouvert ; l'exécution de commandes ne l'est jamais.
        assert assemble.proactif is not None
        permis = set(assemble.proactif.outils_permis("site"))
        assert {"mcp_calc_jeton", "lire_fichier"} <= permis
        assert "executer_commande" not in permis and "creer_carte" not in permis
        assert assemble.boucle._descriptions["mcp_calc_jeton"]["origine"] == "mcp:calc"
    finally:
        assemble.fermer()


def test_mcp_http_cree_et_ferme_client() -> None:
    import httpx2

    config = ServeurMcp(
        transport="http", url="https://exemple.invalid/mcp", outils_exposes=["*"], delai_s=5
    )
    connexion = ConnexionMcp("distant", config, lambda _nom: None)
    cible = connexion._cible()
    assert cible is not None
    client_http = connexion._client_http
    assert isinstance(client_http, httpx2.AsyncClient)
    assert not client_http.is_closed

    # Simule une fin de _vivre (cible invalide) : le client HTTP doit être fermé et remis à None.
    run(connexion._vivre(object()))
    assert connexion._client_http is None
    assert client_http.is_closed
