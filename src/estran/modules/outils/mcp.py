"""Outils fournis par des serveurs MCP, avec liste blanche (EF-OUT-04, ET-PLG-04, ADR 0023).

SDK officiel ``mcp`` (client). Chaque serveur de ``outils.yaml`` est lancé (stdio) ou joint
(Streamable HTTP) au démarrage de l'agent ; seuls les outils de sa liste ``outils_exposes``
deviennent des outils d'Estran, nommés ``mcp_<serveur>_<outil>``. Leurs catégories viennent
de la configuration, jamais du serveur (ses annotations ne sont pas dignes de confiance) ;
sans catégorie configurée, un outil est traité comme à risque. Les secrets sont lus au
lancement et passés au serveur par son environnement ou ses en-têtes : le modèle ne voit que
leur nom (ET-SEC-03). Le résultat est balisé comme donnée externe (ET-SEC-04).
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Callable, Sequence
from typing import Any, ClassVar

from estran.core.evenements import signaler
from estran.core.outils import ServeurMcp, baliser
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente, ErreurTemporaire
from estran.interfaces.types import CategorieAction, StatutEvenement

__all__ = ["ConnexionMcp", "OutilMcp", "demarrer_serveurs_mcp", "nom_outil_mcp"]

LireSecret = Callable[[str], str | None]

#: Sans catégorie configurée : « modification de fichiers », comme tout outil inconnu
#: (``categories_outil``), donc soumis à approbation par défaut.
CATEGORIES_INCONNUES = (CategorieAction.MODIFICATION_FICHIERS,)


def nom_outil_mcp(serveur: str, outil: str) -> str:
    brut = re.sub(r"[^A-Za-z0-9_-]", "_", f"mcp_{serveur}_{outil}")
    return brut[:64]


def _texte_resultat(resultat: Any) -> str:
    morceaux: list[str] = []
    for bloc in getattr(resultat, "content", None) or []:
        nature = getattr(bloc, "type", "")
        if nature == "text":
            morceaux.append(str(bloc.text))
        elif nature == "resource":
            ressource = getattr(bloc, "resource", None)
            texte = getattr(ressource, "text", None)
            uri = getattr(ressource, "uri", "")
            morceaux.append(str(texte) if texte is not None else f"[ressource binaire {uri}]")
        elif nature == "resource_link":
            morceaux.append(f"[lien de ressource : {getattr(bloc, 'uri', '')}]")
        else:
            morceaux.append(f"[contenu {nature or 'inconnu'} omis]")
    structure = getattr(resultat, "structured_content", None)
    if not morceaux and structure is not None:
        import json

        morceaux.append(json.dumps(structure, ensure_ascii=False, default=str))
    return "\n".join(morceaux)


class ConnexionMcp:
    """Une session avec un serveur, tenue par une tâche dédiée (exigence d'anyio : on sort
    du contexte du client dans la tâche qui y est entrée)."""

    def __init__(
        self,
        nom: str,
        config: ServeurMcp,
        lire_secret: LireSecret,
        *,
        serveur: Any | None = None,
    ) -> None:
        self.nom = nom
        self.config = config
        self._lire_secret = lire_secret
        #: Serveur en mémoire (tests) à la place de la commande ou de l'URL.
        self._serveur = serveur
        self._client: Any | None = None
        self._client_http: Any | None = None
        self._outils: list[Any] = []
        self._pret = asyncio.Event()
        self._arret = asyncio.Event()
        self._tache: asyncio.Task[None] | None = None
        self._erreur: BaseException | None = None

    # --- Cycle de vie ----------------------------------------------------------------------

    def _secret(self, nom: str) -> str:
        valeur = self._lire_secret(nom)
        if not valeur:
            raise ErreurConfiguration(
                f"Serveur MCP « {self.nom} » : secret « {nom} » introuvable "
                f"(variable d'environnement {nom.upper()} en attendant le coffre)."
            )
        return valeur

    def _cible(self) -> Any:
        if self._serveur is not None:
            return self._serveur
        if self.config.transport == "stdio":
            from mcp import StdioServerParameters

            env = dict(self.config.env)
            env.update({v: self._secret(s) for v, s in self.config.secrets_env.items()})
            commande, *args = self.config.commande
            return StdioServerParameters(command=commande, args=args, env=env)
        # mcp 2.x exige httpx2.AsyncClient (non fermé par streamable_http_client s'il est fourni).
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        entetes = {e: self._secret(s) for e, s in self.config.secrets_entetes.items()}
        client_http = httpx2.AsyncClient(headers=entetes, timeout=self.config.delai_s)
        self._client_http = client_http
        assert self.config.url is not None
        return streamable_http_client(self.config.url, http_client=client_http)

    async def demarrer(self) -> None:
        cible = self._cible()  # erreurs de configuration levées ici, pas dans la tâche
        self._tache = asyncio.create_task(self._vivre(cible), name=f"estran-mcp-{self.nom}")
        try:
            await asyncio.wait_for(self._pret.wait(), self.config.delai_s)
        except TimeoutError:
            await self.arreter()
            raise ErreurTemporaire(f"Serveur MCP « {self.nom} » : pas de réponse.") from None
        if self._erreur is not None:
            raise ErreurTemporaire(
                f"Serveur MCP « {self.nom} » injoignable : {self._erreur}"
            ) from self._erreur

    async def _vivre(self, cible: Any) -> None:
        from mcp import Client

        try:
            async with Client(cible, read_timeout_seconds=self.config.delai_s) as client:
                self._client = client
                outils: list[Any] = []
                curseur: str | None = None
                while True:
                    page = await client.list_tools(cursor=curseur)
                    outils.extend(page.tools)
                    curseur = page.next_cursor
                    if not curseur:
                        break
                self._outils = outils
                self._pret.set()
                await self._arret.wait()
        except BaseException as exc:
            self._erreur = exc
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            self._client = None
            if self._client_http is not None:
                with contextlib.suppress(Exception):
                    await self._client_http.aclose()
                self._client_http = None
            self._pret.set()

    async def arreter(self) -> None:
        self._arret.set()
        if self._tache is not None:
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(self._tache, 10)
            if not self._tache.done():
                self._tache.cancel()

    # --- Outils ----------------------------------------------------------------------------

    def outils_exposes(self) -> list[OutilMcp]:
        """Outils du serveur présents dans la liste blanche (les autres sont ignorés)."""
        exposes = set(self.config.outils_exposes)
        tous = "*" in exposes
        retenus = [o for o in self._outils if tous or o.name in exposes]
        absents = exposes - {"*"} - {o.name for o in self._outils}
        if absents:
            signaler(
                "mcp.outils_absents", serveur=self.nom, outils=",".join(sorted(absents)),
                statut=StatutEvenement.ERREUR,
            )  # fmt: skip
        return [OutilMcp(self, o) for o in retenus]

    async def appeler(self, outil: str, arguments: dict[str, Any]) -> str:
        client = self._client
        if client is None:
            raise ErreurTemporaire(f"Serveur MCP « {self.nom} » arrêté : {self._erreur}")
        try:
            resultat = await client.call_tool(
                outil, arguments, read_timeout_seconds=self.config.delai_s
            )
        except Exception as exc:
            raise ErreurTemporaire(f"MCP « {self.nom} » : {type(exc).__name__} : {exc}") from exc
        texte = _texte_resultat(resultat)
        if getattr(resultat, "is_error", False):
            raise ErreurPermanente(f"L'outil MCP « {outil} » a échoué : {texte[:2000]}")
        return texte


class OutilMcp:
    """Un outil d'un serveur MCP, vu comme un outil d'Estran."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Outil": "0.1.0"}

    def __init__(self, connexion: ConnexionMcp, outil: Any) -> None:
        self._connexion = connexion
        self._outil = outil
        self.nom = nom_outil_mcp(connexion.nom, str(outil.name))

    def categories(self) -> Sequence[CategorieAction]:
        config = self._connexion.config
        propres = config.categories_outils.get(str(self._outil.name))
        if propres:
            return propres
        return config.categories or CATEGORIES_INCONNUES

    def decrire(self) -> dict[str, Any]:
        schema = dict(self._outil.input_schema or {})
        schema.setdefault("type", "object")
        description = (self._outil.description or self._outil.name).strip()
        return {
            "nom": self.nom,
            "description": f"[MCP {self._connexion.nom}] {description}"[:1024],
            "parametres": schema,
            "categories": [c.value for c in self.categories()],
            "plateformes": ["*"],
            "origine": f"mcp:{self._connexion.nom}",
        }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        texte = await self._connexion.appeler(str(self._outil.name), parametres)
        return baliser("mcp", texte, serveur=self._connexion.nom, outil=str(self._outil.name))


async def demarrer_serveurs_mcp(
    serveurs: dict[str, ServeurMcp], lire_secret: LireSecret
) -> tuple[list[ConnexionMcp], list[OutilMcp], dict[str, str]]:
    """Démarre les serveurs actifs en parallèle ; un serveur en panne n'empêche pas les autres.

    Rend les connexions ouvertes, les outils exposés et les erreurs par serveur.
    """
    connexions = [ConnexionMcp(n, c, lire_secret) for n, c in serveurs.items() if c.actif]
    resultats = await asyncio.gather(*(c.demarrer() for c in connexions), return_exceptions=True)
    ouvertes: list[ConnexionMcp] = []
    outils: list[OutilMcp] = []
    erreurs: dict[str, str] = {}
    for connexion, resultat in zip(connexions, resultats, strict=True):
        if isinstance(resultat, BaseException):
            erreurs[connexion.nom] = str(resultat)
            signaler("mcp.demarrage", serveur=connexion.nom, statut=StatutEvenement.ERREUR,
                     erreur=str(resultat))  # fmt: skip
            continue
        ouvertes.append(connexion)
        exposes = connexion.outils_exposes()
        outils += exposes
        signaler("mcp.demarrage", serveur=connexion.nom, outils=len(exposes))
    return ouvertes, outils, erreurs
