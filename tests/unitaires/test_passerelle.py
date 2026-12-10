"""Passerelle des modèles : un seul LiteLLM pour tous les agents (ADR 0052).

Le serveur tourne dans le test avec le vrai ``FournisseurLiteLLM`` ; ``mock_response`` de
LiteLLM fabrique les réponses localement, aucun appel ne part.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from donnees_modeles import ecrire

from estran.core.appel_modeles import AppelModeles
from estran.core.registre_modeles import ConfigModeles, EntreeModele, charger_config_modeles
from estran.interfaces import ErreurConfiguration, ErreurPermanente, ErreurQuota, ErreurTemporaire
from estran.interfaces.modeles import FournisseurModele
from estran.interfaces.types import MessageModele
from estran.modules.modeles import FournisseurLiteLLM
from estran.modules.modeles.passerelle import (
    NOM_FICHIER,
    VARIABLE_ADRESSE,
    VARIABLE_JETON,
    FournisseurPasserelle,
    ServeurPasserelle,
    ecrire_adresse,
    encoder,
    fabrique_modeles,
)

MESSAGES = [MessageModele(role="system", contenu="Sois bref."),
            MessageModele(role="user", contenu="Bonjour")]  # fmt: skip
JETON = "jeton-de-test"


@pytest.fixture
def config(tmp_path: Path) -> ConfigModeles:
    return charger_config_modeles(*ecrire(tmp_path))


def _fabrique(entree: EntreeModele) -> FournisseurLiteLLM:
    return FournisseurLiteLLM(entree, lire_secret=lambda _nom: "cle-test")


def avec_passerelle(
    dossier: Path,
    corps: Callable[[Path, ServeurPasserelle], Awaitable[Any]],
    fabrique: Callable[[EntreeModele], FournisseurLiteLLM] = _fabrique,
) -> Any:
    async def scenario() -> Any:
        serveur = ServeurPasserelle(JETON, fabrique)
        port = await serveur.demarrer()
        fichier = dossier / NOM_FICHIER
        ecrire_adresse(fichier, port)
        try:
            return await corps(fichier, serveur)
        finally:
            await serveur.fermer()

    return asyncio.run(scenario())


def test_generer_par_la_passerelle(config: ConfigModeles, tmp_path: Path) -> None:
    entree = config.registre.obtenir("fort")

    async def corps(fichier: Path, serveur: ServeurPasserelle) -> None:
        client = FournisseurPasserelle(entree, fichier, JETON)
        assert isinstance(client, FournisseurModele)
        reponse = await client.generer(MESSAGES, parametres={"mock_response": "Salut"})
        assert reponse.contenu == "Salut"
        # Coût calculé avec les prix du registre, comme en direct (EF-BUD-02).
        attendu = (reponse.tokens_entree * 4 + reponse.tokens_sortie * 20) / 1e6
        assert reponse.cout == pytest.approx(attendu)
        assert serveur.appels == 1

    avec_passerelle(tmp_path, corps)


def test_flux_outils_et_comptage(config: ConfigModeles, tmp_path: Path) -> None:
    local = config.registre.obtenir("local")
    appel = {"id": "a1", "type": "function",
             "function": {"name": "meteo", "arguments": '{"ville": "Brest"}'}}  # fmt: skip

    async def corps(fichier: Path, _serveur: ServeurPasserelle) -> None:
        client = FournisseurPasserelle(local, fichier, JETON)
        flux = client.generer_en_flux(MESSAGES, parametres={"mock_response": "Kenavo"})
        assert "".join([m async for m in flux]) == "Kenavo"
        reponse = await client.generer(
            MESSAGES, parametres={"mock_response": "", "mock_tool_calls": [appel]}
        )
        assert reponse.appels_outils == [
            {"id": "a1", "nom": "meteo", "arguments": {"ville": "Brest"}}
        ]
        assert await client.compter_tokens(MESSAGES) > 0
        assert client.capacites() == {c.value for c in local.capacites}

    avec_passerelle(tmp_path, corps)


@pytest.mark.parametrize(
    ("erreur", "attendue"),
    [
        ("quota", ErreurQuota),
        ("cle", ErreurConfiguration),
        ("requete", ErreurPermanente),
        ("panne", ErreurTemporaire),
    ],
)
def test_erreurs_typees_traversent_la_passerelle(
    config: ConfigModeles, tmp_path: Path, erreur: str, attendue: type[Exception]
) -> None:
    import litellm

    exceptions = {
        "quota": litellm.RateLimitError("lim", "anthropic", "m"),
        "cle": litellm.AuthenticationError("non", "anthropic", "m"),
        "requete": litellm.BadRequestError("mauvaise", "m", "anthropic"),
        "panne": litellm.InternalServerError("panne", "anthropic", "m"),
    }

    class Defaillant(FournisseurLiteLLM):
        async def generer(self, *_: Any, **__: Any) -> Any:
            raise exceptions[erreur]

    async def corps(fichier: Path, _serveur: ServeurPasserelle) -> None:
        client = FournisseurPasserelle(config.registre.obtenir("fort"), fichier, JETON)
        with pytest.raises(attendue) as info:
            await client.generer(MESSAGES)
        assert type(info.value) is attendue
        assert "fort" in str(info.value)  # message d'aide du fournisseur conservé

    avec_passerelle(tmp_path, corps, lambda e: Defaillant(e, lire_secret=lambda _n: None))


def test_jeton_refuse(config: ConfigModeles, tmp_path: Path) -> None:
    async def corps(fichier: Path, serveur: ServeurPasserelle) -> None:
        client = FournisseurPasserelle(config.registre.obtenir("fort"), fichier, "mauvais")
        with pytest.raises(ErreurConfiguration, match="Jeton"):
            await client.generer(MESSAGES, parametres={"mock_response": "x"})
        assert serveur.appels == 0

    avec_passerelle(tmp_path, corps)


def test_demande_illisible(tmp_path: Path) -> None:
    async def corps(fichier: Path, _serveur: ServeurPasserelle) -> list[dict[str, Any]]:
        adresse = json.loads(fichier.read_text("utf-8"))
        lecteur, ecrivain = await asyncio.open_connection(adresse["hote"], adresse["port"])
        ecrivain.write(encoder({"jeton": JETON, "op": "generer", "entree": {"nom": "?"}}))
        await ecrivain.drain()
        lignes = [json.loads(ligne) async for ligne in _lignes(lecteur)]
        ecrivain.close()
        return lignes

    lignes = avec_passerelle(tmp_path, corps)
    assert lignes[0]["type"] == "erreur" and lignes[0]["classe"] == "ErreurPermanente"


async def _lignes(lecteur: asyncio.StreamReader) -> AsyncIterator[bytes]:
    while ligne := await lecteur.readline():
        yield ligne


def test_passerelle_absente_erreur_temporaire(config: ConfigModeles, tmp_path: Path) -> None:
    client = FournisseurPasserelle(
        config.registre.obtenir("fort"), tmp_path / NOM_FICHIER, JETON, attente_s=0.6
    )
    with pytest.raises(ErreurTemporaire, match="injoignable"):
        asyncio.run(client.generer(MESSAGES))


def test_passerelle_attendue_pendant_son_demarrage(config: ConfigModeles, tmp_path: Path) -> None:
    """Un appel lancé avant la passerelle attend qu'elle publie son adresse."""
    fichier = tmp_path / NOM_FICHIER

    async def scenario() -> str:
        client = FournisseurPasserelle(config.registre.obtenir("fort"), fichier, JETON)
        appel = asyncio.create_task(client.generer(MESSAGES, parametres={"mock_response": "Ok"}))
        await asyncio.sleep(0.8)
        serveur = ServeurPasserelle(JETON, _fabrique)
        ecrire_adresse(fichier, await serveur.demarrer())
        try:
            return (await appel).contenu
        finally:
            await serveur.fermer()

    assert asyncio.run(scenario()) == "Ok"


def test_repli_d_appel_modeles_par_la_passerelle(config: ConfigModeles, tmp_path: Path) -> None:
    """Réessais et repli restent dans l'agent : la passerelle ne fait qu'un appel à la fois."""
    essais: list[str] = []

    class Capricieux(FournisseurLiteLLM):
        async def generer(self, *args: Any, **kwargs: Any) -> Any:
            essais.append(self.entree.nom)
            if self.entree.nom == "fort":
                raise ErreurQuota("quota")
            return await super().generer(*args, **kwargs)

    async def corps(fichier: Path, _serveur: ServeurPasserelle) -> str:
        appel = AppelModeles(config, lambda e: FournisseurPasserelle(e, fichier, JETON))
        chaine = [config.registre.obtenir("fort"), config.registre.obtenir("secours")]
        resultat = await appel.generer_avec(chaine, MESSAGES, parametres={"mock_response": "Repli"})
        return resultat.modele

    modele = avec_passerelle(tmp_path, corps, lambda e: Capricieux(e, lire_secret=lambda _n: "cle"))
    assert modele == "secours" and essais == ["fort", "secours"]


def test_fabrique_selon_l_environnement(
    config: ConfigModeles, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entree = config.registre.obtenir("fort")
    monkeypatch.delenv(VARIABLE_ADRESSE, raising=False)
    monkeypatch.delenv(VARIABLE_JETON, raising=False)
    assert isinstance(fabrique_modeles()(entree), FournisseurLiteLLM)
    monkeypatch.setenv(VARIABLE_ADRESSE, str(tmp_path / NOM_FICHIER))
    monkeypatch.setenv(VARIABLE_JETON, JETON)
    assert isinstance(fabrique_modeles()(entree), FournisseurPasserelle)


def test_pas_de_prefixe_estran() -> None:
    """``ESTRAN_*`` surcharge estran.yaml : une variable inconnue y serait refusée."""
    assert not VARIABLE_ADRESSE.startswith("ESTRAN_")
    assert not VARIABLE_JETON.startswith("ESTRAN_")
