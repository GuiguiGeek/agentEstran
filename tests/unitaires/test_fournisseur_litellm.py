"""Adaptateur LiteLLM, sans réseau (EF-MOD-03, EF-BUD-02, ET-CTR-03, ET-CFG-05, EF-INS-06).

LiteLLM accepte ``mock_response`` : la réponse est fabriquée localement, aucun appel ne part.
"""

import asyncio
from pathlib import Path
from typing import Any

import litellm
import pytest
from donnees_modeles import ecrire

from estran.core.registre_modeles import ConfigModeles, charger_config_modeles
from estran.interfaces import (
    ErreurConfiguration,
    ErreurPermanente,
    ErreurQuota,
    ErreurTemporaire,
)
from estran.interfaces.types import MessageModele
from estran.modules.modeles import FournisseurLiteLLM
from estran.modules.modeles import tester_modele as diagnostiquer
from estran.modules.modeles.fournisseur_litellm import _sans_raisonnement

MESSAGES = [MessageModele(role="system", contenu="Sois bref."),
            MessageModele(role="user", contenu="Bonjour")]  # fmt: skip


@pytest.fixture
def config(tmp_path: Path) -> ConfigModeles:
    return charger_config_modeles(*ecrire(tmp_path))


def fournisseur(config: ConfigModeles, nom: str, **secrets: str) -> FournisseurLiteLLM:
    return FournisseurLiteLLM(config.registre.obtenir(nom), lire_secret=secrets.get)


def test_identifiants_litellm_par_fournisseur(config: ConfigModeles) -> None:
    assert fournisseur(config, "fort").modele_litellm == "anthropic/claude-opus-5-5"
    assert fournisseur(config, "secours").modele_litellm == "gemini/gemini-3.1-flash-lite"
    assert fournisseur(config, "local").modele_litellm == "openai/qwen3:8b"


def test_arguments_construits_depuis_le_registre(config: ConfigModeles) -> None:
    args = fournisseur(config, "fort", anthropic_cle="cle-test").arguments(
        MESSAGES, parametres={"temperature": 0.2}
    )
    assert args["api_key"] == "cle-test"
    assert args["num_retries"] == 0  # réessais gérés par Estran, pas par LiteLLM
    assert args["max_tokens"] == 16_000
    assert args["timeout"] == 120
    assert args["temperature"] == 0.2  # surcharge de l'appel
    assert args["messages"][1] == {"role": "user", "content": "Bonjour"}


def test_serveur_local_sans_cle(config: ConfigModeles) -> None:
    args = fournisseur(config, "local").arguments(MESSAGES)
    assert args["api_base"] == "http://gpu.local:11434/v1"
    assert args["api_key"] == "sans-cle"


def test_generer_et_cout_depuis_les_prix_du_registre(config: ConfigModeles) -> None:
    f = fournisseur(config, "fort", anthropic_cle="x")
    reponse = asyncio.run(f.generer(MESSAGES, parametres={"mock_response": "Salut"}))
    assert reponse.contenu == "Salut"
    assert reponse.tokens_entree > 0 and reponse.tokens_sortie > 0
    attendu = (reponse.tokens_entree * 4 + reponse.tokens_sortie * 20) / 1e6
    assert reponse.cout == pytest.approx(attendu)


def test_generer_en_flux(config: ConfigModeles) -> None:
    f = fournisseur(config, "local")

    async def lire() -> str:
        morceaux = [
            m async for m in f.generer_en_flux(MESSAGES, parametres={"mock_response": "Kenavo"})
        ]
        return "".join(morceaux)

    assert asyncio.run(lire()) == "Kenavo"


def test_appels_d_outils_decodes(config: ConfigModeles) -> None:
    appel = {"id": "a1", "type": "function",
             "function": {"name": "donner_meteo", "arguments": '{"ville": "Brest"}'}}  # fmt: skip
    f = fournisseur(config, "local")
    reponse = asyncio.run(
        f.generer(MESSAGES, parametres={"mock_response": "", "mock_tool_calls": [appel]})
    )
    assert reponse.appels_outils == [{"id": "a1", "nom": "donner_meteo",
                                      "arguments": {"ville": "Brest"}}]  # fmt: skip


def test_appels_et_resultats_d_outils_renvoyes_au_format_openai() -> None:
    demande = MessageModele(role="assistant", contenu="",
                            appels_outils=[{"id": "a1", "nom": "meteo",
                                            "arguments": {"ville": "Brest"}}])  # fmt: skip
    resultat = MessageModele(role="tool", contenu="pluie", id_appel="a1")
    assert FournisseurLiteLLM._message(demande)["tool_calls"] == [
        {"id": "a1", "type": "function",
         "function": {"name": "meteo", "arguments": '{"ville": "Brest"}'}}
    ]  # fmt: skip
    assert FournisseurLiteLLM._message(resultat) == {
        "role": "tool", "content": "pluie", "tool_call_id": "a1"
    }  # fmt: skip
    assert FournisseurLiteLLM._message(MESSAGES[1]) == {"role": "user", "content": "Bonjour"}


@pytest.mark.parametrize(
    ("exception", "attendue", "indice"),
    [
        (litellm.RateLimitError("lim", "anthropic", "m"), ErreurQuota, "quota"),
        (
            litellm.AuthenticationError("non", "anthropic", "m"),
            ErreurConfiguration,
            "ANTHROPIC_CLE",
        ),
        (litellm.NotFoundError("absent", "anthropic", "m"), ErreurConfiguration, "identifiant"),
        (litellm.Timeout("lent", "m", "anthropic"), ErreurTemporaire, "Connexion"),
        (litellm.APIConnectionError("coupé", "anthropic", "m"), ErreurTemporaire, "Connexion"),
        (litellm.ServiceUnavailableError("503", "anthropic", "m"), ErreurTemporaire, "passagère"),
        (
            litellm.ContextWindowExceededError("long", "m", "anthropic"),
            ErreurPermanente,
            "Contexte",
        ),
        (litellm.BadRequestError("mauvais", "m", "anthropic"), ErreurPermanente, "refusée"),
    ],
)
def test_ctr03_erreurs_typees_et_marche_a_suivre(
    config: ConfigModeles, exception: Exception, attendue: type[Exception], indice: str
) -> None:
    f = fournisseur(config, "fort")
    with pytest.raises(attendue, match=indice):
        asyncio.run(f.generer(MESSAGES, parametres={"mock_response": exception}))


def test_ins06_serveur_local_injoignable_explique(config: ConfigModeles) -> None:
    erreur = fournisseur(config, "local").traduire_erreur(
        litellm.APIConnectionError("refused", "openai", "qwen3:8b")
    )
    assert isinstance(erreur, ErreurTemporaire)
    assert "Ollama ou vLLM" in str(erreur) and "http://gpu.local:11434/v1" in str(erreur)


def test_comptage_par_estimation_et_par_tokenizer(config: ConfigModeles) -> None:
    estime = asyncio.run(fournisseur(config, "local").compter_tokens(MESSAGES))
    compte = asyncio.run(fournisseur(config, "fort").compter_tokens(MESSAGES))
    assert estime > 0 and compte > 0


def test_sans_raisonnement_coupe_sans_balise_de_fin(config: ConfigModeles) -> None:
    assert _sans_raisonnement("<think>raisonnement coupé sans balise de fin") == ""
    assert _sans_raisonnement("Réponse utile\n<think>coupé") == "Réponse utile"
    f = fournisseur(config, "local")
    reponse = asyncio.run(
        f.generer(MESSAGES, parametres={"mock_response": "<think>raisonnement coupé"})
    )
    assert reponse.contenu == ""


def test_estimer_inclut_appels_outils() -> None:
    sans_appels = [MessageModele(role="assistant", contenu="")]
    contenu_volumineux = "ligne de fichier\n" * 200
    avec_appels = [
        MessageModele(
            role="assistant",
            contenu="",
            appels_outils=[
                {
                    "id": "a1",
                    "nom": "ecrire_fichier",
                    "arguments": {"chemin": "a.txt", "contenu": contenu_volumineux},
                }
            ],
        )
    ]
    total_sans = FournisseurLiteLLM._estimer(sans_appels)
    total_avec = FournisseurLiteLLM._estimer(avec_appels)
    assert total_avec > total_sans + 500


def test_capacites_et_cout_estime(config: ConfigModeles) -> None:
    f = fournisseur(config, "fort")
    assert f.capacites() == {"outils", "thinking"}
    assert f.estimer_cout(1_000_000, 1_000_000) == pytest.approx(24)


class FournisseurSimule(FournisseurLiteLLM):
    """Injecte ``mock_response`` dans chaque appel, pour tester le diagnostic hors ligne."""

    def __init__(self, *args: Any, outil: bool = True, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.outil = outil

    def arguments(self, messages: Any, outils: Any = (), parametres: Any = None) -> dict[str, Any]:
        args = super().arguments(messages, outils, parametres)
        args["mock_response"] = "OK"
        if outils and self.outil:
            args["mock_tool_calls"] = [{"id": "t", "type": "function", "function":
                                        {"name": "donner_meteo", "arguments": "{}"}}]  # fmt: skip
        return args


def test_cfg05_tester_un_modele(config: ConfigModeles) -> None:
    entree = config.registre.obtenir("fort")
    rapport = asyncio.run(
        diagnostiquer(entree, FournisseurSimule(entree, lire_secret=lambda _: "x"))
    )
    statuts = {e.nom: e.statut for e in rapport.etapes}
    assert statuts["Comptage de tokens"] == "ok"
    assert statuts["Connexion et latence"] == "ok"
    assert statuts["Capacité « outils »"] == "ok"
    assert statuts["Capacité « thinking »"] == "non_verifie"
    assert rapport.reussi
    assert next(e for e in rapport.etapes if e.nom == "Connexion et latence").duree_ms is not None


def test_cfg05_capacite_outils_declaree_mais_absente(config: ConfigModeles) -> None:
    entree = config.registre.obtenir("local")
    rapport = asyncio.run(diagnostiquer(entree, FournisseurSimule(entree, outil=False)))
    assert not rapport.reussi
    assert "retirez « outils »" in rapport.etapes[-1].detail


def test_cfg05_echec_de_connexion_arrete_le_test(config: ConfigModeles) -> None:
    class Injoignable(FournisseurLiteLLM):
        def arguments(self, *a: Any, **k: Any) -> dict[str, Any]:
            args = super().arguments(*a, **k)
            args["mock_response"] = litellm.APIConnectionError("refused", "openai", "qwen3:8b")
            return args

    entree = config.registre.obtenir("local")
    rapport = asyncio.run(diagnostiquer(entree, Injoignable(entree)))
    assert not rapport.reussi
    assert rapport.etapes[-1].nom == "Connexion"
    assert "Ollama" in rapport.etapes[-1].detail
