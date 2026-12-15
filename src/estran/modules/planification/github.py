"""Issues GitHub pour le déclencheur ``github`` (ADR 0071).

Relève les issues ouvertes d'un dépôt qui portent une étiquette, et y publie des
commentaires (accusé de réception, résultat de la carte). Connexions sortantes seulement,
vers ``api.github.com`` : rien à exposer sur Internet. Le jeton, limité au dépôt, est lu
dans le coffre par le planificateur à chaque relève.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from estran.interfaces.erreurs import ErreurConfiguration, ErreurTemporaire

__all__ = ["API_GITHUB", "IssuesGitHub"]

API_GITHUB = "https://api.github.com"
#: Taille d'une page de l'API (son maximum).
PAR_PAGE = 100
#: Pages lues au plus par relève : 1 000 issues, puis le reste au tour suivant n'arrive
#: jamais (tri par création croissante), mais aucun dépôt suivi n'en a autant d'ouvertes.
PAGES_MAX = 10
TEXTE_MAX = 20_000


class IssuesGitHub:
    """Implémente ``SourceIssues`` avec l'API REST de GitHub."""

    def __init__(self, client: Callable[[], httpx.AsyncClient] | None = None) -> None:
        self._client = client or (lambda: httpx.AsyncClient(timeout=30, follow_redirects=False))

    @staticmethod
    def _entetes(jeton: str) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {jeton}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Estran",
        }

    async def _appel(self, methode: str, chemin: str, jeton: str, **options: Any) -> Any:
        try:
            async with self._client() as client:
                reponse = await client.request(
                    methode, f"{API_GITHUB}{chemin}", headers=self._entetes(jeton), **options
                )
        except httpx.HTTPError as exc:
            raise ErreurTemporaire(f"API GitHub injoignable : {exc}") from exc
        if _limite_de_debit(reponse):
            attente = reponse.headers.get("retry-after")
            precision = f", attendre {attente} s" if attente else ""
            raise ErreurTemporaire(
                f"API GitHub : limite de débit atteinte ({reponse.status_code}{precision}) ; "
                "nouvel essai à la prochaine relève."
            )
        if reponse.status_code in (401, 403, 404):
            raise ErreurConfiguration(
                f"GitHub refuse l'accès ({reponse.status_code}) : vérifier le dépôt et que le "
                "jeton donne « Issues » en lecture et écriture."
            )
        if reponse.status_code >= 500:
            raise ErreurTemporaire(f"API GitHub indisponible ({reponse.status_code}).")
        if reponse.status_code >= 400:
            raise ErreurConfiguration(
                f"API GitHub : erreur {reponse.status_code} : {reponse.text[:500]}"
            )
        return reponse.json() if reponse.content else None

    async def issues(self, depot: str, etiquette: str, jeton: str) -> list[dict[str, Any]]:
        """Issues ouvertes portant l'étiquette, de la plus ancienne à la plus récente.

        Lit les pages successives (l'API mélange issues et pull requests, ces dernières sont
        écartées), jusqu'à une page incomplète ou ``PAGES_MAX``.
        """
        resultat = []
        for page in range(1, PAGES_MAX + 1):
            brutes = await self._appel(
                "GET", f"/repos/{depot}/issues", jeton,
                params={"labels": etiquette, "state": "open", "sort": "created",
                        "direction": "asc", "per_page": PAR_PAGE, "page": page},
            )  # fmt: skip
            if not isinstance(brutes, list):
                break
            for issue in brutes:
                if not isinstance(issue, dict) or "pull_request" in issue:
                    continue
                resultat.append({
                    "numero": int(issue["number"]),
                    "titre": str(issue.get("title") or "")[:300],
                    "texte": str(issue.get("body") or "")[:TEXTE_MAX],
                    "auteur": str((issue.get("user") or {}).get("login") or ""),
                    "url": str(issue.get("html_url") or ""),
                })  # fmt: skip
            if len(brutes) < PAR_PAGE:
                break
        return resultat

    async def commenter(self, depot: str, numero: int, texte: str, jeton: str) -> None:
        await self._appel(
            "POST", f"/repos/{depot}/issues/{numero}/comments", jeton, json={"body": texte}
        )


def _limite_de_debit(reponse: httpx.Response) -> bool:
    """429, ou 403 de limitation (primaire : quota épuisé ; secondaire : ``Retry-After``).

    GitHub répond 403 aussi bien pour un jeton sans droit que pour une limite de débit : seule
    la limite est passagère, il ne faut pas la prendre pour une erreur de configuration.
    """
    if reponse.status_code == 429:
        return True
    if reponse.status_code != 403:
        return False
    if "retry-after" in reponse.headers or reponse.headers.get("x-ratelimit-remaining") == "0":
        return True
    try:
        message = str((reponse.json() or {}).get("message") or "")
    except ValueError:
        return False
    return "rate limit" in message.lower()
