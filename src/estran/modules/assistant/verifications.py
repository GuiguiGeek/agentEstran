"""Vérifications immédiates de l'assistant (EF-INS-06, ADR 0043).

Chaque vérification rend un résultat en quelques secondes au plus, avec un message en
français et la marche à suivre quand ça ne va pas. Aucune ne coûte d'argent : les clés
d'API sont essayées sur la liste des modèles du fournisseur (gratuite), pas sur une
génération.

Le transport HTTP est injectable : les tests et le serveur de démonstration n'appellent
jamais les vrais services.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from estran.core.registre_modeles import Fournisseur
from estran.diagnostic_reseau import Cause, diagnostiquer

__all__ = [
    "PAGES_CLES",
    "Verification",
    "chercher_utilisateurs_telegram",
    "verifier_cle",
    "verifier_dossier",
    "verifier_serveur_local",
    "verifier_telegram",
]

DELAI_S = 10.0
FICHIERS_MAX = 20_000

#: Où créer une clé, montré dans la marche à suivre.
PAGES_CLES = {
    Fournisseur.ANTHROPIC: "https://console.anthropic.com/settings/keys",
    Fournisseur.GOOGLE: "https://aistudio.google.com/apikey",
    Fournisseur.OPENAI: "https://platform.openai.com/api-keys",
}
NOMS = {
    Fournisseur.ANTHROPIC: "Anthropic",
    Fournisseur.GOOGLE: "Google",
    Fournisseur.OPENAI: "OpenAI",
    Fournisseur.COMPATIBLE_OPENAI: "le serveur de modèles",
}


@dataclass
class Verification:
    ok: bool
    message: str
    #: Marche à suivre, une étape par élément.
    aide: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    #: Causes possibles d'un échec, chacune avec sa résolution (ADR 0053).
    causes: list[dict[str, str]] = field(default_factory=list)
    #: Erreur technique exacte, pour chercher plus loin.
    detail_technique: str = ""

    def en_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "message": self.message,
            "aide": self.aide,
            "details": self.details,
            "causes": self.causes,
            "detail_technique": self.detail_technique,
        }


def _client(transport: httpx.AsyncBaseTransport | None) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport, timeout=DELAI_S, follow_redirects=False)


def _injoignable(nom: str, exc: Exception) -> Verification:
    diagnostic = diagnostiquer(exc, nom)
    return Verification(
        False,
        f"Impossible de joindre {nom} : {diagnostic.resume}.",
        causes=[c.en_dict() for c in diagnostic.causes],
        detail_technique=diagnostic.detail,
    )


async def verifier_cle(
    fournisseur: Fournisseur,
    cle: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Verification:
    """Essaie la clé sur la liste des modèles du fournisseur (gratuit, sans génération)."""
    cle = cle.strip()
    nom = NOMS.get(fournisseur, str(fournisseur))
    page = PAGES_CLES.get(fournisseur)
    if not cle:
        return Verification(False, "Saisissez la clé d'API avant de la vérifier.")
    if any(c.isspace() for c in cle):
        return Verification(
            False,
            "La clé contient une espace ou un retour à la ligne.",
            ["Copiez la clé à nouveau, d'un seul tenant, depuis la page du fournisseur."],
        )
    if fournisseur is Fournisseur.ANTHROPIC:
        url = "https://api.anthropic.com/v1/models"
        entetes = {"x-api-key": cle, "anthropic-version": "2023-06-01"}
    elif fournisseur is Fournisseur.GOOGLE:
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        entetes = {"x-goog-api-key": cle}
    elif fournisseur is Fournisseur.OPENAI:
        url = "https://api.openai.com/v1/models"
        entetes = {"Authorization": f"Bearer {cle}"}
    else:
        return Verification(False, f"Pas de vérification de clé pour {nom}.")
    try:
        async with _client(transport) as client:
            reponse = await client.get(url, headers=entetes)
    except httpx.HTTPError as exc:
        return _injoignable(nom, exc)
    if reponse.status_code == 200:
        return Verification(True, f"Clé acceptée par {nom}.")
    if reponse.status_code in (400, 401, 403):
        aide = [
            "Vérifiez que la clé a été copiée en entier, sans le texte qui l'entoure.",
            "Vérifiez qu'elle n'a pas été révoquée et que le compte a un moyen de paiement ou "
            "un palier gratuit actif.",
        ]
        if page:
            aide.append(f"Au besoin, créez une nouvelle clé sur {page}")
        return Verification(False, f"{nom} refuse cette clé (code {reponse.status_code}).", aide)
    if reponse.status_code == 429:
        return Verification(
            True,
            f"Clé acceptée par {nom}, mais la limite de requêtes est atteinte pour l'instant.",
            ["Rien à faire : Estran attendra et réessaiera. Vérifiez vos quotas si ça dure."],
        )
    return Verification(
        False,
        f"{nom} a répondu de façon inattendue (code {reponse.status_code}).",
        ["Réessayez dans quelques minutes : le service peut être perturbé."],
    )


async def verifier_serveur_local(
    point_acces: str,
    identifiant: str | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Verification:
    """Serveur compatible OpenAI (Ollama, vLLM, LM Studio) : ``GET <point_acces>/models``."""
    point_acces = point_acces.strip().rstrip("/")
    if not point_acces.startswith(("http://", "https://")):
        return Verification(
            False,
            "L'adresse doit commencer par http:// ou https://.",
            ["Exemple pour Ollama sur cette machine : http://127.0.0.1:11434/v1"],
        )
    try:
        async with _client(transport) as client:
            reponse = await client.get(f"{point_acces}/models")
    except httpx.HTTPError as exc:
        verification = _injoignable(point_acces, exc)
        locales = [
            Cause(
                "Le serveur de modèles n'est pas lancé.",
                "Lancez-le (Ollama : « ollama serve », ou ouvrez l'application Ollama).",
            ),
            Cause(
                "L'adresse ou le port est faux.",
                "Ports usuels : Ollama 11434, LM Studio 1234, vLLM 8000, suivis de /v1.",
            ),
            Cause(
                "Le serveur est sur une autre machine et n'écoute que sur elle-même.",
                "Faites-le écouter sur le réseau (Ollama : OLLAMA_HOST=0.0.0.0) et ouvrez "
                "le port dans son pare-feu.",
            ),
        ]
        verification.causes = [c.en_dict() for c in locales] + verification.causes
        return verification
    if reponse.status_code != 200:
        return Verification(
            False,
            f"Le serveur répond, mais pas comme un serveur compatible OpenAI (code "
            f"{reponse.status_code}).",
            ["Vérifiez que l'adresse se termine par /v1 (Ollama : http://hote:11434/v1)."],
        )
    try:
        modeles = [str(m.get("id")) for m in reponse.json().get("data", []) if m.get("id")]
    except (ValueError, AttributeError):
        modeles = []
    details = {"modeles": modeles[:50]}
    if identifiant and modeles and identifiant not in modeles:
        return Verification(
            False,
            f"Serveur joignable, mais le modèle « {identifiant} » n'y est pas installé.",
            [
                f"Installez-le (Ollama : « ollama pull {identifiant} »), ou choisissez l'un des "
                "modèles présents.",
            ],
            details,
        )
    if not modeles:
        return Verification(
            False,
            "Serveur joignable, mais aucun modèle n'y est installé.",
            ["Installez un modèle (Ollama : « ollama pull qwen3:8b »), puis vérifiez à nouveau."],
            details,
        )
    return Verification(
        True, f"Serveur joignable : {len(modeles)} modèle(s) disponible(s).", [], details
    )


def _telegram(jeton: str, methode: str) -> str:
    return f"https://api.telegram.org/bot{jeton}/{methode}"


def _jeton_valide(jeton: str) -> bool:
    identifiant, deux_points, secret = jeton.partition(":")
    return bool(deux_points) and identifiant.isdigit() and len(secret) >= 30


async def verifier_telegram(
    jeton: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> Verification:
    """Jeton de bot : ``getMe`` rend le nom du bot."""
    jeton = jeton.strip()
    if not _jeton_valide(jeton):
        return Verification(
            False,
            "Ce texte n'a pas la forme d'un jeton de bot Telegram (chiffres, deux-points, puis "
            "une trentaine de caractères).",
            [
                "Dans Telegram, ouvrez une conversation avec @BotFather.",
                "Envoyez /newbot, choisissez un nom puis un identifiant finissant par « bot ».",
                "Copiez le jeton qu'il vous donne et collez-le ici.",
            ],
        )
    try:
        async with _client(transport) as client:
            reponse = await client.get(_telegram(jeton, "getMe"))
    except httpx.HTTPError as exc:
        return _injoignable("Telegram", exc)
    if reponse.status_code in (401, 404):
        return Verification(
            False,
            "Telegram ne reconnaît pas ce jeton.",
            [
                "Vérifiez qu'il a été copié en entier.",
                "S'il a été régénéré, demandez le nouveau à @BotFather avec /token.",
            ],
        )
    try:
        bot = reponse.json().get("result") or {}
    except ValueError:
        bot = {}
    if reponse.status_code != 200 or not bot.get("username"):
        return Verification(
            False,
            f"Réponse inattendue de Telegram (code {reponse.status_code}).",
            ["Réessayez dans un instant."],
        )
    return Verification(
        True,
        f"Bot reconnu : @{bot['username']}.",
        [
            f"Dans Telegram, ouvrez @{bot['username']} et envoyez-lui /start.",
            "Puis cherchez votre identifiant ci-dessous, pour que seul vous puissiez le commander.",
        ],
        {"bot": bot["username"]},
    )


async def chercher_utilisateurs_telegram(
    jeton: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> Verification:
    """Personnes qui ont écrit au bot récemment (``getUpdates``) : identifiant et nom."""
    try:
        async with _client(transport) as client:
            reponse = await client.get(_telegram(jeton.strip(), "getUpdates"))
    except httpx.HTTPError as exc:
        return _injoignable("Telegram", exc)
    if reponse.status_code == 409:
        return Verification(
            False,
            "Le bot est déjà relevé par un autre programme (Estran est peut-être déjà lancé avec "
            "ce bot).",
            ["Arrêtez l'autre programme, ou saisissez votre identifiant à la main."],
        )
    try:
        resultats = reponse.json().get("result") or []
    except ValueError:
        resultats = []
    personnes: dict[int, dict[str, Any]] = {}
    for mise_a_jour in resultats:
        message = mise_a_jour.get("message") or mise_a_jour.get("edited_message") or {}
        auteur = message.get("from") or {}
        if isinstance(auteur.get("id"), int) and not auteur.get("is_bot"):
            nom = " ".join(p for p in (auteur.get("first_name"), auteur.get("last_name")) if p)
            personnes[auteur["id"]] = {
                "id": auteur["id"],
                "nom": nom or "(sans nom)",
                "pseudo": auteur.get("username"),
            }
    if not personnes:
        return Verification(
            False,
            "Personne n'a encore écrit au bot.",
            ["Envoyez /start au bot depuis votre compte Telegram, puis cherchez à nouveau."],
        )
    return Verification(
        True,
        f"{len(personnes)} personne(s) trouvée(s).",
        [],
        {"personnes": list(personnes.values())},
    )


def verifier_dossier(chemin_texte: str) -> Verification:
    """Dossier source du RAG : existe, se lit, contient des fichiers, n'est pas trop large."""
    if not chemin_texte.strip():
        return Verification(False, "Saisissez le chemin d'un dossier.")
    chemin = Path(chemin_texte.strip()).expanduser()
    if not chemin.is_absolute():
        return Verification(
            False,
            "Donnez un chemin complet (par exemple /home/moi/Documents ou C:\\Users\\moi\\Notes).",
        )
    if not chemin.exists():
        return Verification(
            False,
            f"Ce dossier n'existe pas sur cette machine : {chemin}",
            ["Vérifiez l'orthographe ; sur une installation sans écran, le chemin est celui de "
             "la machine d'Estran, pas de l'appareil qui affiche cette page."],
        )  # fmt: skip
    if not chemin.is_dir():
        return Verification(False, f"C'est un fichier, pas un dossier : {chemin}")
    if not os.access(chemin, os.R_OK | os.X_OK):
        return Verification(
            False,
            f"Estran n'a pas le droit de lire ce dossier : {chemin}",
            ["Donnez le droit de lecture au compte qui fait tourner Estran, ou choisissez un "
             "autre dossier."],
        )  # fmt: skip
    if chemin == Path(chemin.anchor) or chemin == Path.home():
        return Verification(
            False,
            "Ce dossier est trop large : choisissez un sous-dossier qui contient les documents "
            "utiles à l'agent.",
        )
    fichiers = 0
    taille = 0
    for racine, dossiers, noms in os.walk(chemin):
        dossiers[:] = [d for d in dossiers if not d.startswith(".")]
        for nom in noms:
            fichiers += 1
            try:
                taille += Path(racine, nom).stat().st_size
            except OSError:
                continue
            if fichiers >= FICHIERS_MAX:
                break
        if fichiers >= FICHIERS_MAX:
            break
    if fichiers == 0:
        return Verification(False, "Ce dossier est vide.", ["Choisissez un dossier qui contient "
                                                              "des documents."])  # fmt: skip
    mo = round(taille / 1024 / 1024, 1)
    if fichiers >= FICHIERS_MAX:
        return Verification(
            True,
            f"Dossier lisible, plus de {FICHIERS_MAX} fichiers : l'indexation sera longue.",
            ["Choisir un sous-dossier plus ciblé donnera des réponses plus pertinentes."],
            {"fichiers": fichiers, "taille_mo": mo},
        )
    return Verification(
        True,
        f"Dossier lisible : {fichiers} fichier(s), {mo:g} Mo.",
        [],
        {"fichiers": fichiers, "taille_mo": mo},
    )
