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
#: Issues lues au plus par relève (une page de l'API).
ISSUES_MAX = 50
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
        if reponse.status_code in (401, 403, 404):
            raise ErreurConfiguration(
                f"GitHub refuse l'accès ({reponse.status_code}) : vérifier le dépôt et que le "
                "jeton donne « Issues » en lecture et écriture."
            )
        if reponse.status_code == 429 or reponse.status_code >= 500:
            raise ErreurTemporaire(f"API GitHub indisponible ({reponse.status_code}).")
        if reponse.status_code >= 400:
            raise ErreurConfiguration(
                f"API GitHub : erreur {reponse.status_code} : {reponse.text[:500]}"
            )
        return reponse.json() if reponse.content else None

    async def issues(self, depot: str, etiquette: str, jeton: str) -> list[dict[str, Any]]:
        brutes = await self._appel(
            "GET", f"/repos/{depot}/issues", jeton,
            params={"labels": etiquette, "state": "open", "sort": "created",
                    "direction": "asc", "per_page": ISSUES_MAX},
        )  # fmt: skip
        resultat = []
        for issue in brutes or []:
            if not isinstance(issue, dict) or "pull_request" in issue:
                continue
            resultat.append({
                "numero": int(issue["number"]),
                "titre": str(issue.get("title") or "")[:300],
                "texte": str(issue.get("body") or "")[:TEXTE_MAX],
                "auteur": str((issue.get("user") or {}).get("login") or ""),
                "url": str(issue.get("html_url") or ""),
            })  # fmt: skip
        return resultat

    async def commenter(self, depot: str, numero: int, texte: str, jeton: str) -> None:
        await self._appel(
            "POST", f"/repos/{depot}/issues/{numero}/comments", jeton, json={"body": texte}
        )
