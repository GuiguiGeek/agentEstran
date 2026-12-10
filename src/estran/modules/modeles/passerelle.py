"""Passerelle des modèles : un seul LiteLLM pour tous les agents de la machine (ADR 0052).

Importer LiteLLM coûte environ 260 Mo de mémoire par processus (plus de 2 000 modules de
types). Sur le Raspberry Pi, chaque agent le chargeait pour lui seul. Le superviseur lance
donc un processus « passerelle » qui seul importe LiteLLM ; les agents et leurs sous-agents
lui envoient leurs appels sur une connexion locale.

- **Protocole** : TCP sur ``127.0.0.1`` (Windows, macOS, Linux et Pi de la même façon), une
  connexion par appel, une ligne JSON par message. La demande porte un jeton tiré au hasard
  par le superviseur à chaque démarrage et transmis aux enfants par leur environnement (le
  bac à sable ne le transmet pas : il ne garde qu'une liste fermée de variables).
- **Isolation** : la passerelle ne garde rien entre deux appels. Elle reçoit l'entrée du
  registre de l'agent (sa configuration relue à chaud, sans décalage) et rend la réponse ;
  budgets, réessais, replis, files de ressources et traces restent dans l'agent. Les clés
  d'API sont lues par la passerelle dans le coffre : l'agent n'en a plus besoin.
- **Pannes** : un appel qui ne trouve pas la passerelle attend sa relance par le superviseur
  (adresse relue dans ``passerelle.json``), puis échoue en ``ErreurTemporaire`` : les
  réessais et le repli d'``AppelModeles`` s'appliquent. La passerelle s'arrête d'elle-même
  quand son entrée standard se ferme (superviseur arrêté ou tué).

Sans les variables :data:`VARIABLE_ADRESSE` et :data:`VARIABLE_JETON` (agent lancé à la
main, tests, ``passerelle_modeles: false``), :func:`fabrique_modeles` rend
``FournisseurLiteLLM`` : LiteLLM est alors chargé dans le processus, comme avant.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hmac
import json
import logging
import os
import sys
import threading
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Any, ClassVar

from estran.core.registre_modeles import TOKENIZER_ESTIMATION, EntreeModele
from estran.interfaces.erreurs import (
    ErreurConfiguration,
    ErreurEstran,
    ErreurPermanente,
    ErreurQuota,
    ErreurTemporaire,
)
from estran.interfaces.modeles import FournisseurModele
from estran.interfaces.types import MessageModele, ReponseModele
from estran.modules.modeles.fournisseur_litellm import FournisseurLiteLLM

journal = logging.getLogger("estran.passerelle")

#: Chemin du fichier d'adresse de la passerelle (``<racine>/passerelle.json``). Pas de
#: préfixe ``ESTRAN_`` : il est réservé aux surcharges d'``estran.yaml`` (ET-CFG-04).
VARIABLE_ADRESSE = "PASSERELLE_ESTRAN"
#: Jeton exigé de chaque demande.
VARIABLE_JETON = "PASSERELLE_ESTRAN_JETON"
NOM_FICHIER = "passerelle.json"
HOTE = "127.0.0.1"
#: Taille maximale d'une ligne : un long contexte avec images tient largement dedans.
LIMITE_LIGNE = 64 * 1024 * 1024
#: Attente maximale de la passerelle (démarrage ou relance) avant d'abandonner l'appel.
ATTENTE_PASSERELLE_S = 60.0
#: Marge ajoutée au délai du modèle avant de déclarer la passerelle muette.
MARGE_DELAI_S = 30.0

_ERREURS: dict[str, type[ErreurEstran]] = {
    c.__name__: c for c in (ErreurTemporaire, ErreurQuota, ErreurPermanente, ErreurConfiguration)
}


# --- Protocole ---------------------------------------------------------------------------


def encoder(message: dict[str, Any]) -> bytes:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def erreur_vers_dict(exc: BaseException) -> dict[str, Any]:
    classe = next((n for n, c in _ERREURS.items() if type(exc) is c), None)
    if classe is None:
        classe = next((n for n, c in _ERREURS.items() if isinstance(exc, c)), "ErreurTemporaire")
    return {"type": "erreur", "classe": classe, "message": str(exc) or type(exc).__name__}


def erreur_depuis_dict(message: dict[str, Any]) -> ErreurEstran:
    classe = _ERREURS.get(str(message.get("classe")), ErreurTemporaire)
    return classe(str(message.get("message", "Erreur de la passerelle des modèles.")))


def ecrire_adresse(chemin: Path, port: int) -> None:
    """Écriture atomique : un agent ne lit jamais un fichier à moitié écrit."""
    provisoire = chemin.with_suffix(".json.tmp")
    contenu = {"hote": HOTE, "port": port, "pid": os.getpid()}
    provisoire.write_text(json.dumps(contenu) + "\n", encoding="utf-8")
    provisoire.replace(chemin)


def lire_adresse(chemin: Path) -> tuple[str, int] | None:
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
        return str(donnees["hote"]), int(donnees["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


# --- Serveur (processus passerelle) ------------------------------------------------------

FabriqueLiteLLM = Callable[[EntreeModele], FournisseurLiteLLM]


class ServeurPasserelle:
    """Sert les appels des agents avec un seul LiteLLM chargé (sans état entre deux appels)."""

    def __init__(self, jeton: str, fabrique: FabriqueLiteLLM = FournisseurLiteLLM) -> None:
        if not jeton:
            raise ErreurConfiguration(f"Passerelle des modèles sans jeton ({VARIABLE_JETON}).")
        self._jeton = jeton.encode()
        self._fabrique = fabrique
        self._serveur: asyncio.Server | None = None
        self.appels = 0

    async def demarrer(self, port: int = 0) -> int:
        self._serveur = await asyncio.start_server(self._servir, HOTE, port, limit=LIMITE_LIGNE)
        return int(self._serveur.sockets[0].getsockname()[1])

    async def fermer(self) -> None:
        if self._serveur is not None:
            self._serveur.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._serveur.wait_closed(), 5)

    async def _servir(self, lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
        try:
            ligne = await lecteur.readline()
            demande = json.loads(ligne)
            if not isinstance(demande, dict) or not hmac.compare_digest(
                str(demande.get("jeton", "")).encode(), self._jeton
            ):
                ecrivain.write(encoder({"type": "erreur", "classe": "ErreurConfiguration",
                                        "message": "Jeton de la passerelle refusé."}))  # fmt: skip
                return
            self.appels += 1
            async with contextlib.aclosing(self._traiter(demande)) as reponses:
                async for reponse in reponses:
                    ecrivain.write(encoder(reponse))
                    await ecrivain.drain()
        except (ValueError, asyncio.LimitOverrunError, asyncio.IncompleteReadError) as exc:
            with contextlib.suppress(Exception):
                ecrivain.write(encoder({"type": "erreur", "classe": "ErreurPermanente",
                                        "message": f"Demande illisible : {exc}"}))  # fmt: skip
        except (ConnectionError, OSError):
            return  # l'agent est parti (arrêt, crash) : rien à lui répondre
        finally:
            with contextlib.suppress(Exception):
                await ecrivain.drain()
                ecrivain.close()

    async def _traiter(self, demande: dict[str, Any]) -> AsyncGenerator[dict[str, Any]]:
        operation = demande.get("op")
        if operation == "ping":
            yield {"type": "pong", "pid": os.getpid()}
            return
        try:
            entree = EntreeModele.model_validate(demande["entree"])
            messages = [MessageModele.model_validate(m) for m in demande.get("messages", [])]
            outils = list(demande.get("outils") or [])
            parametres = demande.get("parametres")
        except Exception as exc:
            yield {"type": "erreur", "classe": "ErreurPermanente",
                   "message": f"Demande invalide pour la passerelle : {exc}"}  # fmt: skip
            return
        fournisseur = self._fabrique(entree)
        try:
            if operation == "generer":
                reponse = await fournisseur.generer(messages, outils, parametres)
                yield {"type": "reponse", "reponse": reponse.model_dump(mode="json")}
            elif operation == "flux":
                async for morceau in fournisseur.generer_en_flux(messages, outils, parametres):
                    yield {"type": "morceau", "texte": morceau}
                yield {"type": "fin"}
            elif operation == "compter":
                yield {"type": "nombre", "valeur": await fournisseur.compter_tokens(messages)}
            else:
                yield {"type": "erreur", "classe": "ErreurPermanente",
                       "message": f"Opération inconnue : {operation!r}."}  # fmt: skip
        except Exception as exc:
            if not isinstance(exc, ErreurEstran):
                exc = fournisseur.traduire_erreur(exc)
            yield erreur_vers_dict(exc)


# --- Client (agents et sous-agents) ------------------------------------------------------


class FournisseurPasserelle:
    """``FournisseurModele`` qui confie l'appel à la passerelle de la machine."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"FournisseurModele": "0.1.0"}

    def __init__(
        self,
        entree: EntreeModele,
        fichier_adresse: Path,
        jeton: str,
        attente_s: float = ATTENTE_PASSERELLE_S,
    ) -> None:
        self.entree = entree
        self._fichier = fichier_adresse
        self._jeton = jeton
        self._attente_s = attente_s

    # Contrat FournisseurModele ----------------------------------------------------------

    async def generer(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> ReponseModele:
        echange = self._echanger("generer", messages, outils, parametres)
        async with contextlib.aclosing(echange) as reponses:
            async for reponse in reponses:
                if reponse.get("type") == "reponse":
                    return ReponseModele.model_validate(reponse["reponse"])
        raise ErreurTemporaire("La passerelle des modèles a coupé l'appel sans réponse.")

    async def generer_en_flux(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        echange = self._echanger("flux", messages, outils, parametres)
        async with contextlib.aclosing(echange) as reponses:
            async for reponse in reponses:
                if reponse.get("type") == "morceau":
                    yield str(reponse.get("texte", ""))
                elif reponse.get("type") == "fin":
                    return
        raise ErreurTemporaire("La passerelle des modèles a coupé le flux avant sa fin.")

    async def compter_tokens(self, messages: Sequence[MessageModele]) -> int:
        if self.entree.tokenizer == TOKENIZER_ESTIMATION:
            return FournisseurLiteLLM._estimer(messages)
        try:
            async with contextlib.aclosing(self._echanger("compter", messages)) as reponses:
                async for reponse in reponses:
                    if reponse.get("type") == "nombre":
                        return int(reponse["valeur"])
        except ErreurEstran:
            pass
        return FournisseurLiteLLM._estimer(messages)  # repli prudent, comme en direct

    def capacites(self) -> set[str]:
        return {c.value for c in self.entree.capacites}

    def estimer_cout(self, tokens_entree: int, tokens_sortie: int) -> float:
        return self.entree.estimer_cout(tokens_entree, tokens_sortie)

    # Échange ----------------------------------------------------------------------------

    async def _echanger(
        self,
        operation: str,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> AsyncGenerator[dict[str, Any]]:
        demande = {
            "jeton": self._jeton,
            "op": operation,
            "entree": self.entree.model_dump(mode="json"),
            "messages": [m.model_dump(mode="json") for m in messages],
            "outils": list(outils),
            "parametres": parametres,
        }
        lecteur, ecrivain = await self._connecter()
        delai = self.entree.parametres.delai_s + MARGE_DELAI_S
        try:
            ecrivain.write(encoder(demande))
            await ecrivain.drain()
            while True:
                ligne = await asyncio.wait_for(lecteur.readline(), delai)
                if not ligne:
                    return  # connexion fermée : l'appelant dit ce qui manque
                reponse = json.loads(ligne)
                if reponse.get("type") == "erreur":
                    raise erreur_depuis_dict(reponse)
                yield reponse
        except TimeoutError as exc:
            raise ErreurTemporaire(
                f"La passerelle des modèles ne répond plus depuis {delai:.0f} s."
            ) from exc
        except (ConnectionError, OSError, ValueError, asyncio.LimitOverrunError) as exc:
            raise ErreurTemporaire(
                f"Liaison avec la passerelle des modèles perdue : {exc}"
            ) from exc
        finally:
            ecrivain.close()
            with contextlib.suppress(Exception):
                await ecrivain.wait_closed()

    async def _connecter(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """Connexion à l'adresse publiée ; attend la passerelle si elle (re)démarre."""
        limite = time.monotonic() + self._attente_s
        derniere: Exception | None = None
        while True:
            adresse = lire_adresse(self._fichier)
            if adresse is not None:
                try:
                    return await asyncio.open_connection(*adresse, limit=LIMITE_LIGNE)
                except OSError as exc:
                    derniere = exc
            if time.monotonic() >= limite:
                raise ErreurTemporaire(
                    "Passerelle des modèles injoignable "
                    f"({derniere or f'{self._fichier.name} absent'}) : le superviseur la relance ;"
                    " voir la page Débogage ou journaux/passerelle.log si cela dure."
                )
            await asyncio.sleep(0.5)


def fabrique_modeles() -> Callable[[EntreeModele], FournisseurModele]:
    """Passerelle si le superviseur en a lancé une, sinon LiteLLM dans le processus."""
    fichier = os.environ.get(VARIABLE_ADRESSE)
    jeton = os.environ.get(VARIABLE_JETON)
    if not fichier or not jeton:
        return FournisseurLiteLLM
    chemin = Path(fichier)
    return lambda entree: FournisseurPasserelle(entree, chemin, jeton)


# --- Processus ---------------------------------------------------------------------------


def _surveiller_entree(boucle: asyncio.AbstractEventLoop, arret: asyncio.Event) -> None:
    """Fil qui lit l'entrée standard : sa fermeture (superviseur parti) arrête la passerelle."""

    def lire() -> None:
        with contextlib.suppress(Exception):
            while sys.stdin.buffer.read(4096):
                pass
        boucle.call_soon_threadsafe(arret.set)

    threading.Thread(target=lire, name="estran-passerelle-entree", daemon=True).start()


async def servir(racine: Path, jeton: str, prechauffer: bool = True) -> None:
    serveur = ServeurPasserelle(jeton)
    port = await serveur.demarrer()
    arret = asyncio.Event()
    _surveiller_entree(asyncio.get_running_loop(), arret)
    if prechauffer:
        # Import tout de suite, hors de la boucle : le premier appel n'attend pas.
        from estran.modules.modeles.fournisseur_litellm import _module_litellm

        await asyncio.to_thread(_module_litellm)
    ecrire_adresse(racine / NOM_FICHIER, port)
    print(json.dumps({"pret": True, "port": port}), flush=True)
    journal.info("Passerelle des modèles prête sur %s:%s", HOTE, port)
    try:
        await arret.wait()
    finally:
        await serveur.fermer()


def main(arguments: Sequence[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description="Passerelle des modèles d'Estran (ADR 0052)")
    analyseur.add_argument("--racine", type=Path, required=True)
    analyseur.add_argument("--env", type=Path)
    analyseur.add_argument("--journal", help="Section « journal » d'estran.yaml, en JSON")
    args = analyseur.parse_args(arguments)
    from estran.certificats import utiliser_magasin_systeme

    utiliser_magasin_systeme()
    if args.env is not None and args.env.is_file():
        from dotenv import load_dotenv

        load_dotenv(args.env, override=False)
    from estran.modules.coffre import installer_coffre

    installer_coffre(args.racine)
    journalisation = _journaliser(args.racine, args.journal)
    jeton = os.environ.get(VARIABLE_JETON, "")
    if not jeton:
        print(f"{VARIABLE_JETON} absent : la passerelle est lancée par le superviseur.",
              file=sys.stderr)  # fmt: skip
        journalisation.fermer()
        return 2
    try:
        asyncio.run(servir(args.racine, jeton))
    finally:
        journalisation.fermer()
    return 0


def _journaliser(racine: Path, brut: str | None) -> Any:
    """Journal de la passerelle (ADR 0054) : fichier et base, réglés par le superviseur ;
    la console n'est gardée que sans eux (le superviseur relaie la sortie d'erreur)."""
    from estran.core.config import ConfigJournal
    from estran.modules.telemetrie.journal import configurer_journalisation

    config = ConfigJournal.model_validate_json(brut) if brut else ConfigJournal()
    return configurer_journalisation(
        racine, config, "passerelle", console=not (config.fichiers.actif or config.base)
    )


if __name__ == "__main__":
    sys.exit(main())
