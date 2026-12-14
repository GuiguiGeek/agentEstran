"""Implémentation par défaut de ``FournisseurModele`` via LiteLLM (EF-MOD-03, ET-CTR-03).

Un seul format d'appel pour Claude, Gemini, OpenAI et tout serveur compatible OpenAI
(Ollama ou vLLM sur la machine GPU du réseau). LiteLLM n'est importé qu'au premier appel,
avec la table de prix embarquée (aucun téléchargement au démarrage) : le coût est de toute
façon calculé avec les prix du registre (EF-BUD-02).

Les erreurs de LiteLLM sont traduites en erreurs typées d'Estran, avec un message en
français qui dit quoi faire (EF-INS-06).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from types import ModuleType
from typing import Any, ClassVar

from estran.core.registre_modeles import (
    TOKENIZER_ESTIMATION,
    EntreeModele,
    Fournisseur,
    estimer_tokens,
)
from estran.interfaces.erreurs import (
    ErreurConfiguration,
    ErreurEstran,
    ErreurPermanente,
    ErreurQuota,
    ErreurTemporaire,
)
from estran.interfaces.types import MessageModele, ReponseModele

LecteurSecret = Callable[[str], str | None]

#: Préfixe LiteLLM de chaque fournisseur du registre.
PREFIXES: dict[Fournisseur, str] = {
    Fournisseur.ANTHROPIC: "anthropic",
    Fournisseur.GOOGLE: "gemini",
    Fournisseur.OPENAI: "openai",
    Fournisseur.COMPATIBLE_OPENAI: "openai",
}

#: Sortie demandée au plus sans flux à un fournisseur distant, pour rester sous ses délais
#: HTTP. Un serveur local (compatible OpenAI) reçoit ``sortie_max`` tel quel : son délai est
#: celui du registre (ADR 0076).
SORTIE_PAR_DEFAUT = 16_000

#: Fins de génération qui signalent une sortie coupée par la limite de tokens.
FINS_TRONQUEES = frozenset({"length", "max_tokens"})

#: Longueur gardée du détail d'une erreur du fournisseur.
LONGUEUR_DETAIL = 600

_litellm: ModuleType | None = None


def _module_litellm() -> ModuleType:
    """Importe LiteLLM sans réseau ni télémétrie."""
    global _litellm
    if _litellm is None:
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        import litellm

        litellm.telemetry = False
        litellm.suppress_debug_info = True
        _litellm = litellm
    return _litellm


def secret_depuis_environnement(nom: str) -> str | None:
    """Lecteur de secret par défaut : coffre du processus (ADR 0041).

    Le secret ``anthropic_cle`` se lit d'abord dans la variable ``ANTHROPIC_CLE``, puis dans
    le trousseau du système, puis dans ``coffre.json``. Le nom est gardé pour compatibilité.
    """
    from estran.modules.coffre import lire_secret

    return lire_secret(nom)


class FournisseurLiteLLM:
    """Appelle le modèle d'une entrée du registre au travers de LiteLLM."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"FournisseurModele": "0.1.0"}

    def __init__(
        self, entree: EntreeModele, lire_secret: LecteurSecret = secret_depuis_environnement
    ) -> None:
        self.entree = entree
        self._lire_secret = lire_secret

    @property
    def modele_litellm(self) -> str:
        return f"{PREFIXES[self.entree.fournisseur]}/{self.entree.identifiant}"

    @property
    def sortie_demandee(self) -> int:
        """Tokens de sortie demandés : ``sortie_max`` du registre, plafonné pour un
        fournisseur distant seulement (ADR 0076)."""
        if self.entree.fournisseur is Fournisseur.COMPATIBLE_OPENAI:
            return self.entree.sortie_max
        return min(self.entree.sortie_max, SORTIE_PAR_DEFAUT)

    # Contrat FournisseurModele ----------------------------------------------------------

    async def generer(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> ReponseModele:
        litellm = _module_litellm()
        try:
            reponse = await litellm.acompletion(**self.arguments(messages, outils, parametres))
        except Exception as exc:
            raise self.traduire_erreur(exc) from exc
        return self._lire_reponse(reponse)

    async def generer_en_flux(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        litellm = _module_litellm()
        arguments = self.arguments(messages, outils, parametres) | {"stream": True}
        try:
            flux = await litellm.acompletion(**arguments)
            async for morceau in flux:
                if not morceau.choices:
                    continue
                texte = morceau.choices[0].delta.content
                if texte:
                    yield texte
        except Exception as exc:
            raise self.traduire_erreur(exc) from exc

    async def compter_tokens(self, messages: Sequence[MessageModele]) -> int:
        if self.entree.tokenizer == TOKENIZER_ESTIMATION:
            return self._estimer(messages)
        litellm = _module_litellm()
        try:
            nombre: int = await asyncio.to_thread(
                litellm.token_counter,
                model=self.modele_litellm,
                messages=[self._message(m) for m in messages],
            )
        except Exception:
            return self._estimer(messages)  # repli prudent (spécifications techniques, 6.3)
        return nombre

    def capacites(self) -> set[str]:
        return {c.value for c in self.entree.capacites}

    def estimer_cout(self, tokens_entree: int, tokens_sortie: int) -> float:
        return self.entree.estimer_cout(tokens_entree, tokens_sortie)

    # Construction de la requête ----------------------------------------------------------

    def arguments(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Arguments de ``litellm.acompletion`` : registre, puis surcharges de l'appel."""
        p = self.entree.parametres
        arguments: dict[str, Any] = {
            "model": self.modele_litellm,
            "messages": [self._message(m) for m in messages],
            "max_tokens": self.sortie_demandee,
            "timeout": p.delai_s,
            "num_retries": 0,  # les réessais et replis sont gérés par AppelModeles
        }
        if self.entree.point_acces:
            arguments["api_base"] = self.entree.point_acces
        cle = self._lire_secret(self.entree.secret) if self.entree.secret else None
        if cle:
            arguments["api_key"] = cle
        elif self.entree.fournisseur is Fournisseur.COMPATIBLE_OPENAI:
            arguments["api_key"] = "sans-cle"  # Ollama et vLLM n'en exigent pas
        if p.temperature is not None:
            arguments["temperature"] = p.temperature
        if p.effort is not None:
            arguments["reasoning_effort"] = p.effort
        if p.budget_thinking is not None:
            arguments["thinking"] = {"type": "enabled", "budget_tokens": p.budget_thinking}
        if outils:
            arguments["tools"] = list(outils)
        arguments.update(p.supplementaires)
        arguments.update(parametres or {})
        return arguments

    @staticmethod
    def _message(message: MessageModele) -> dict[str, Any]:
        sortie: dict[str, Any] = {"role": message.role, "content": message.contenu}
        if message.appels_outils:
            sortie["tool_calls"] = [
                {
                    "id": appel.get("id"),
                    "type": "function",
                    "function": {
                        "name": appel.get("nom"),
                        "arguments": json.dumps(
                            arguments_objet(appel.get("arguments")), ensure_ascii=False
                        ),
                    },
                }
                for appel in message.appels_outils
            ]
        if message.id_appel is not None:
            sortie["tool_call_id"] = message.id_appel
        return sortie

    @staticmethod
    def _estimer(messages: Sequence[MessageModele]) -> int:
        total = 0
        for m in messages:
            texte = m.contenu if isinstance(m.contenu, str) else json.dumps(m.contenu)
            total += estimer_tokens(texte) + 4  # surcoût par message (rôle, séparateurs)
            if m.appels_outils:
                total += estimer_tokens(json.dumps(m.appels_outils, ensure_ascii=False))
        return total

    # Lecture de la réponse ---------------------------------------------------------------

    def _lire_reponse(self, reponse: Any) -> ReponseModele:
        choix = reponse.choices[0]
        message = choix.message
        appels = [
            {
                "id": appel.id,
                "nom": appel.function.name,
                "arguments": _json_ou_texte(appel.function.arguments),
            }
            for appel in (getattr(message, "tool_calls", None) or [])
        ]
        usage = getattr(reponse, "usage", None)
        entree = int(getattr(usage, "prompt_tokens", 0) or 0)
        sortie = int(getattr(usage, "completion_tokens", 0) or 0)
        details = getattr(usage, "prompt_tokens_details", None)
        cache_lu = int(getattr(details, "cached_tokens", 0) or 0)
        cache_ecrit = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        cout = self.entree.prix.cout(
            max(0, entree - cache_lu - cache_ecrit), sortie, cache_lu, cache_ecrit
        )
        contenu = _sans_raisonnement(message.content or "")
        if not appels:
            # Petits modèles locaux : appels écrits dans le texte quand le serveur ne les a
            # pas reconnus (gabarit de discussion absent ou mal choisi, ADR 0057).
            contenu, appels = appels_dans_texte(contenu)
        fin = str(getattr(choix, "finish_reason", "") or "").lower()
        return ReponseModele(
            contenu=contenu,
            appels_outils=appels,
            tokens_entree=entree,
            tokens_sortie=sortie,
            cout=cout,
            tronquee=fin in FINS_TRONQUEES,
        )

    # Erreurs -----------------------------------------------------------------------------

    def traduire_erreur(self, exc: Exception) -> ErreurEstran:
        """Erreur LiteLLM → erreur typée, avec la marche à suivre (EF-INS-06)."""
        if isinstance(exc, ErreurEstran):
            return exc
        from litellm import exceptions as e

        m = self.entree
        detail = detail_erreur(exc)
        ou = f"« {m.nom} » ({m.fournisseur.value}, {m.identifiant})"

        if isinstance(exc, e.RateLimitError | e.BudgetExceededError):
            return ErreurQuota(
                f"Limite de débit ou quota atteint pour {ou}. Estran bascule sur le modèle de "
                f"repli ; si cela dure, vérifiez le quota du compte. Détail : {detail}"
            )
        if isinstance(exc, e.AuthenticationError | e.PermissionDeniedError):
            return ErreurConfiguration(
                f"Clé d'API absente ou refusée pour {ou}. {self._aide_secret()} Détail : {detail}"
            )
        if isinstance(exc, e.NotFoundError):
            return ErreurConfiguration(
                f"Modèle introuvable chez le fournisseur pour {ou}. Vérifiez « identifiant » "
                f"dans modeles.yaml{self._aide_local()}. Détail : {detail}"
            )
        connexion = "connection error" in detail.lower() or "connexion" in detail.lower()
        if isinstance(exc, e.Timeout | e.APIConnectionError) or connexion:
            return ErreurTemporaire(
                f"Connexion impossible ou trop lente pour {ou}"
                f"{self._aide_local() or ' : vérifiez la connexion Internet'}. Détail : {detail}"
            )
        if isinstance(exc, e.ContextWindowExceededError):
            return ErreurPermanente(
                f"Contexte trop long pour {ou} (fenêtre de {m.fenetre} tokens). Compactez le "
                f"contexte ou choisissez un modèle à plus grande fenêtre. Détail : {detail}"
            )
        if isinstance(exc, e.BadRequestError | e.UnprocessableEntityError):
            return ErreurPermanente(f"Requête refusée par {ou}. Détail : {detail}")
        statut = getattr(exc, "status_code", None)
        if isinstance(statut, int) and statut < 500 and statut != 408:
            return ErreurPermanente(f"Erreur {statut} renvoyée pour {ou}. Détail : {detail}")
        return ErreurTemporaire(f"Panne passagère pour {ou}{self._aide_local()}. Détail : {detail}")

    def _aide_secret(self) -> str:
        if self.entree.secret:
            return (
                f"Enregistrez la clé dans le secret « {self.entree.secret} » (en développement : "
                f"variable {self.entree.secret.upper()} dans .env)."
            )
        variables = {
            Fournisseur.ANTHROPIC: "ANTHROPIC_API_KEY",
            Fournisseur.GOOGLE: "GEMINI_API_KEY",
            Fournisseur.OPENAI: "OPENAI_API_KEY",
        }
        variable = variables.get(self.entree.fournisseur)
        if variable:
            return f"Ajoutez « secret » à l'entrée du registre, ou définissez {variable}."
        return "Ajoutez « secret » à l'entrée du registre si le serveur exige une clé."

    def _aide_local(self) -> str:
        if self.entree.fournisseur is not Fournisseur.COMPATIBLE_OPENAI:
            return ""
        return (
            f" : vérifiez qu'Ollama ou vLLM tourne et répond à {self.entree.point_acces} depuis "
            "cette machine, et que le modèle y est installé (ollama pull <modèle>)"
        )


_RAISONNEMENT = re.compile(r"<think>.*?</think>\s*", re.DOTALL)
_APPEL_TEXTE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def _sans_raisonnement(texte: str) -> str:
    """Retire le raisonnement ``<think>…</think>`` laissé dans le texte par certains serveurs
    locaux : il n'est ni un livrable ni à renvoyer au modèle."""
    if "think>" not in texte:
        return texte
    texte = _RAISONNEMENT.sub("", texte)
    # Balise </think> orpheline : tout ce qui précède </think> est à jeter.
    if "</think>" in texte:
        texte = texte.split("</think>", 1)[1]
    # Raisonnement coupé avant </think> (ex. max_tokens) : tout depuis <think> est à jeter.
    if "<think>" in texte:
        texte = texte.split("<think>", 1)[0]
    return texte.strip()


def appels_dans_texte(texte: str) -> tuple[str, list[dict[str, Any]]]:
    """Appels d'outils écrits dans le texte au format ``<tool_call>{json}</tool_call>``
    (Qwen, Hermes) : rend le texte sans eux et les appels au format d'Estran."""
    if "<tool_call>" not in texte:
        return texte, []
    appels: list[dict[str, Any]] = []
    for brut in _APPEL_TEXTE.findall(texte):
        try:
            donnees = json.loads(brut)
        except json.JSONDecodeError:
            continue
        if not isinstance(donnees, dict) or not isinstance(donnees.get("name"), str):
            continue
        appels.append({
            "id": f"appel_{uuid.uuid4().hex[:12]}",
            "nom": donnees["name"],
            "arguments": _json_ou_texte(donnees.get("arguments", {})),
        })  # fmt: skip
    if not appels:
        return texte, []
    return _APPEL_TEXTE.sub("", texte).strip(), appels


def arguments_objet(arguments: Any) -> dict[str, Any]:
    """Arguments d'un appel d'outil toujours sous forme d'objet JSON (ADR 0076).

    Le gabarit Jinja de Qwen sous llama.cpp (« Unexpected argument types. Expected dict ») et
    Gemini (``functionCall.args``) refusent tout autre type. Un appel coupé par la limite de
    sortie laisse un texte JSON incomplet : il est gardé, borné, sous une clé explicite.
    """
    if arguments is None:
        return {}
    if isinstance(arguments, str):
        arguments = _json_ou_texte(arguments)
        if isinstance(arguments, str) and not arguments.strip():
            return {}
    if isinstance(arguments, dict):
        return arguments
    texte = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
    if len(texte) > 2000:
        texte = texte[:2000] + f"[… {len(texte) - 2000} caractères omis]"
    return {"arguments_illisibles": texte}


_MESSAGE_JSON = re.compile(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"')


def detail_erreur(exc: Exception) -> str:
    """Détail lisible d'une erreur du fournisseur, sur une ligne.

    Gemini et llama.cpp rendent un corps JSON sur plusieurs lignes : seule la première
    (« BadRequestError - { ») était gardée. Le champ ``message`` est cherché d'abord.
    """
    brut = str(exc).strip()
    if not brut:
        return type(exc).__name__
    trouve = _MESSAGE_JSON.search(brut)
    if trouve:
        try:
            message = json.loads(f'"{trouve.group(1)}"')
        except json.JSONDecodeError:
            message = trouve.group(1)
        entete = brut.split("{", 1)[0].strip(" -:")
        brut = f"{entete} : {message}" if entete else message
    texte = " ".join(brut.split())
    if len(texte) > LONGUEUR_DETAIL:
        texte = texte[:LONGUEUR_DETAIL] + "…"
    return texte


def _json_ou_texte(arguments: Any) -> Any:
    if isinstance(arguments, str):
        try:
            return json.loads(arguments)
        except json.JSONDecodeError:
            return arguments
    return arguments
