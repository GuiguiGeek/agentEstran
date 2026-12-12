"""Réponses coupées par la limite de sortie et historique accepté partout (ADR 0076).

Cas trouvé sous Windows avec Qwen servi par llama-server (--jinja, contexte 262144) : chaque
génération s'arrêtait à 8192 tokens au milieu d'un appel ``ecrire_fichier``. Les arguments
incomplets, renvoyés en chaîne JSON, faisaient échouer le gabarit Jinja de Qwen (« Unexpected
argument types. Expected dict », erreur 500), puis le repli Gemini (``functionCall.args``
doit être un objet).
"""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from donnees_modeles import ecrire
from litellm.exceptions import BadRequestError
from litellm.litellm_core_utils.prompt_templates.factory import (
    convert_to_gemini_tool_call_invoke,
)

from estran.core.registre_modeles import ConfigModeles, charger_config_modeles
from estran.interfaces.types import MessageModele
from estran.modules.modeles import FournisseurLiteLLM
from estran.modules.modeles.fournisseur_litellm import (
    SORTIE_PAR_DEFAUT,
    arguments_objet,
    detail_erreur,
)

HTML_COUPE = '{"chemin": "tableau.html", "contenu": "<!DOCTYPE html>\\n<html lang=\\"fr\\">\\n<he'


@pytest.fixture
def config(tmp_path: Path) -> ConfigModeles:
    return charger_config_modeles(*ecrire(tmp_path))


def reponse_brute(contenu: str = "", fin: str = "stop", appels: list[tuple[str, str]] = ()) -> Any:  # type: ignore[assignment]
    message = SimpleNamespace(
        content=contenu,
        tool_calls=[
            SimpleNamespace(id=f"a{i}", function=SimpleNamespace(name=nom, arguments=args))
            for i, (nom, args) in enumerate(appels)
        ],
    )
    usage = SimpleNamespace(prompt_tokens=4000, completion_tokens=8192)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=fin)],
                           usage=usage)  # fmt: skip


def test_serveur_local_recoit_sa_sortie_max_sans_plafond(config: ConfigModeles) -> None:
    entree = config.registre.obtenir("local").model_copy(
        update={"fenetre": 262144, "sortie_max": 32768}
    )
    assert FournisseurLiteLLM(entree).arguments([])["max_tokens"] == 32768


def test_fournisseur_distant_reste_plafonne(config: ConfigModeles) -> None:
    f = FournisseurLiteLLM(config.registre.obtenir("secours"), lire_secret=lambda _: "x")
    assert f.arguments([])["max_tokens"] == SORTIE_PAR_DEFAUT


def test_fin_length_signale_une_reponse_tronquee(config: ConfigModeles) -> None:
    f = FournisseurLiteLLM(config.registre.obtenir("local"))
    coupee = f._lire_reponse(reponse_brute("<!DOCTYPE html>", fin="length"))
    assert coupee.tronquee and coupee.contenu == "<!DOCTYPE html>"
    assert not f._lire_reponse(reponse_brute("fini")).tronquee


def test_appel_coupe_garde_ses_arguments_en_texte(config: ConfigModeles) -> None:
    f = FournisseurLiteLLM(config.registre.obtenir("local"))
    r = f._lire_reponse(reponse_brute(fin="length", appels=[("ecrire_fichier", HTML_COUPE)]))
    assert r.tronquee and r.appels_outils[0]["arguments"] == HTML_COUPE


@pytest.mark.parametrize(
    ("arguments", "attendu"),
    [
        ({"ville": "Brest"}, {"ville": "Brest"}),
        ('{"ville": "Brest"}', {"ville": "Brest"}),
        (None, {}),
        ("", {}),
        ("  ", {}),
        (HTML_COUPE, {"arguments_illisibles": HTML_COUPE}),
        (["a", 1], {"arguments_illisibles": '["a", 1]'}),
    ],
)
def test_arguments_toujours_un_objet(arguments: Any, attendu: dict[str, Any]) -> None:
    assert arguments_objet(arguments) == attendu


def test_arguments_illisibles_bornes() -> None:
    texte = arguments_objet("x" * 10_000)["arguments_illisibles"]
    assert len(texte) < 2100 and "omis" in texte


def message_avec(arguments: Any) -> dict[str, Any]:
    demande = MessageModele(role="assistant", contenu="",
                            appels_outils=[{"id": "a1", "nom": "ecrire_fichier",
                                            "arguments": arguments}])  # fmt: skip
    fonction: dict[str, Any] = FournisseurLiteLLM._message(demande)["tool_calls"][0]["function"]
    return fonction


@pytest.mark.parametrize("arguments", [HTML_COUPE, None, "", {"chemin": "a.html"}])
def test_historique_accepte_par_llama_cpp(arguments: Any) -> None:
    """llama.cpp décode la chaîne ``arguments`` puis le gabarit de Qwen exige un objet."""
    assert isinstance(json.loads(message_avec(arguments)["arguments"]), dict)


@pytest.mark.parametrize("arguments", [HTML_COUPE, None, {"chemin": "a.html"}])
def test_historique_accepte_par_gemini(arguments: Any) -> None:
    """LiteLLM convertit l'appel pour Gemini : ``args`` doit être un objet (Struct)."""
    message = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "a1", "type": "function", "function": message_avec(arguments)}]}  # fmt: skip
    parties = convert_to_gemini_tool_call_invoke(message)  # type: ignore[arg-type]
    assert isinstance(parties[0]["function_call"]["args"], dict)


def test_detail_d_erreur_gemini_lisible(config: ConfigModeles) -> None:
    corps = (
        'GeminiException BadRequestError - {\n  "error": {\n    "code": 400,\n'
        '    "message": "Invalid value at \'contents[3].parts[0].function_call.args\' '
        '(type.googleapis.com/google.protobuf.Struct), \\"<html\\"",\n'
        '    "status": "INVALID_ARGUMENT"\n  }\n}\n'
    )
    exc = BadRequestError(corps, "gemini-3.1-flash-lite", "gemini")
    detail = detail_erreur(exc)
    assert "function_call.args" in detail and '"<html"' in detail and "\n" not in detail
    f = FournisseurLiteLLM(config.registre.obtenir("secours"))
    assert "function_call.args" in str(f.traduire_erreur(exc))


def test_detail_d_erreur_sans_json() -> None:
    assert detail_erreur(RuntimeError("  ligne 1\nligne 2 ")) == "ligne 1 ligne 2"
    assert detail_erreur(RuntimeError()) == "RuntimeError"
    assert len(detail_erreur(RuntimeError("x" * 5000))) <= 601
