"""Accès depuis le téléphone par Tailscale (ADR 0097).

Estran ne s'expose jamais lui-même : il pilote le ``tailscaled`` déjà installé sur la machine
par sa ligne de commande ``tailscale`` (aucun code de Tailscale embarqué, aucun compte créé à
la place de la personne).

- :class:`ClientTailscale` lit l'état (``status --json``), lance la connexion au tailnet
  (``login --json`` : lien de connexion, à ouvrir sur n'importe quel appareil), lit et
  modifie la publication ``serve`` ;
- :class:`AccesTelephone` publie l'interface en HTTPS **dans le tailnet seulement**
  (``tailscale serve``, certificat reconnu de ``<machine>.<tailnet>.ts.net``), jamais sur
  Internet (``funnel`` n'est jamais appelé, et une publication ouverte par ``funnel`` est
  refusée). Ce qu'Estran a publié est noté dans ``<racine>/telephone.json`` : il ne retire que
  cela, et laisse en place une publication qu'il n'a pas créée ou qui a été modifiée depuis.

La sécurité tient en trois verrous, contrôlés par l'API (voir :mod:`estran.api.telephone`) :
le tailnet (seuls ses appareils joignent l'adresse), le mot de passe ou la clé d'accès
d'Estran (exigés de chaque appareil, ADR 0038/0050) et, au choix, la liste des comptes
Tailscale admis (en-tête ``Tailscale-User-Login`` posé par ``serve``).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

__all__ = [
    "FICHIER",
    "URL_ADMIN_DNS",
    "URL_TELECHARGEMENT",
    "AccesTelephone",
    "ClientTailscale",
    "ErreurTailscale",
    "EtatTailscale",
    "trouver_tailscale",
]

FICHIER = "telephone.json"
PORT_HTTPS = 443
URL_TELECHARGEMENT = "https://tailscale.com/download"
#: Console d'administration : MagicDNS et certificats HTTPS se cochent ici.
URL_ADMIN_DNS = "https://login.tailscale.com/admin/dns"
DELAI_COMMANDE_S = 20.0
DELAI_PUBLICATION_S = 45.0
DELAI_LIEN_S = 20.0

Executeur = Callable[[Sequence[str], float], "subprocess.CompletedProcess[str]"]
#: Lance ``tailscale login --json`` en arrière-plan et rend le lien de connexion (ou rien).
Connecteur = Callable[[Sequence[str], float], "str | None"]


class ErreurTailscale(Exception):
    """Échec expliqué : message, causes possibles avec leur résolution, détail technique."""

    def __init__(
        self,
        message: str,
        causes: Sequence[tuple[str, str]] = (),
        detail: str | None = None,
        *,
        statut: int = 409,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.causes = list(causes)
        self.detail = detail
        self.statut = statut


@dataclass
class EtatTailscale:
    """Ce que dit ``tailscale status --json``, ramené à ce dont l'assistant a besoin."""

    #: ``absent`` (pas installé), ``injoignable`` (service arrêté ou accès refusé),
    #: ``connexion`` (connexion au tailnet à faire), ``arrete`` (déconnecté), ``actif``.
    etat: str
    installe: bool = False
    #: Nom complet de la machine dans le tailnet, sans le point final.
    nom: str | None = None
    adresses: list[str] = field(default_factory=list)
    #: Certificats HTTPS activés pour ce tailnet (nom présent dans ``CertDomains``).
    https: bool = False
    tailnet: str | None = None
    lien_connexion: str | None = None
    detail: str | None = None

    def vers_dict(self) -> dict[str, Any]:
        return asdict(self)


def trouver_tailscale() -> str | None:
    """Chemin de la commande ``tailscale``, aussi aux emplacements d'installation usuels."""
    trouve = shutil.which("tailscale")
    if trouve:
        return trouve
    candidats: list[Path] = []
    if sys.platform == "win32":
        for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            base = os.environ.get(variable)
            if base:
                candidats.append(Path(base) / "Tailscale" / "tailscale.exe")
    elif sys.platform == "darwin":
        candidats.append(Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale"))
        candidats.append(Path("/usr/local/bin/tailscale"))
        candidats.append(Path("/opt/homebrew/bin/tailscale"))
    for candidat in candidats:
        if candidat.is_file():
            return str(candidat)
    return None


def _executer(arguments: Sequence[str], delai: float) -> subprocess.CompletedProcess[str]:
    """Exécuteur réel : pas de shell, sortie capturée, délai borné, sans fenêtre sous Windows."""
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(
            list(arguments),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=delai,
            check=False,
            stdin=subprocess.DEVNULL,
            **options,
        )
    except subprocess.TimeoutExpired as exc:
        sortie = exc.stdout if isinstance(exc.stdout, str) else ""
        erreur = exc.stderr if isinstance(exc.stderr, str) else ""
        return subprocess.CompletedProcess(list(arguments), 124, sortie, erreur or "délai dépassé")
    except OSError as exc:
        return subprocess.CompletedProcess(list(arguments), 127, "", str(exc))


def _premier_objet_json(texte: str) -> dict[str, Any] | None:
    """Premier objet JSON d'une sortie qui en enchaîne plusieurs (``login --json``)."""
    debut = texte.find("{")
    if debut < 0:
        return None
    try:
        objet, _ = json.JSONDecoder().raw_decode(texte[debut:])
    except ValueError:
        return None
    return objet if isinstance(objet, dict) else None


def _connecter(arguments: Sequence[str], delai: float) -> str | None:
    """Lance ``tailscale login --json`` en arrière-plan ; rend le premier lien de connexion.

    Le processus reste en vie après le lien : il attend que la personne ait validé la
    connexion (borné par ``--timeout``), puis s'arrête seul.
    """
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        processus = subprocess.Popen(
            list(arguments),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **options,
        )
    except OSError:
        return None
    lu: list[str] = []
    trouve = threading.Event()
    lien: list[str] = []

    def lire() -> None:
        assert processus.stdout is not None
        for ligne in processus.stdout:
            lu.append(ligne)
            objet = _premier_objet_json("".join(lu))
            if objet is not None:
                url = objet.get("AuthURL")
                if isinstance(url, str) and url:
                    lien.append(url)
                trouve.set()
                # On continue de vider la sortie pour que le processus ne bloque pas.
        trouve.set()

    threading.Thread(target=lire, name="tailscale-login", daemon=True).start()
    trouve.wait(delai)
    return lien[0] if lien else None


class ClientTailscale:
    """La commande ``tailscale`` de la machine, appelée sans shell."""

    def __init__(
        self,
        executable: str | None = None,
        *,
        executer: Executeur = _executer,
        connecter: Connecteur = _connecter,
        trouver: Callable[[], str | None] = trouver_tailscale,
    ) -> None:
        self._executable = executable
        self._executer = executer
        self._connecter = connecter
        self._trouver = trouver

    @property
    def executable(self) -> str | None:
        if self._executable is None:
            self._executable = self._trouver()
        return self._executable

    def _lancer(
        self, *arguments: str, delai: float = DELAI_COMMANDE_S
    ) -> subprocess.CompletedProcess[str]:
        executable = self.executable
        if executable is None:
            raise ErreurTailscale(
                "Tailscale n'est pas installé sur cette machine.",
                [
                    (
                        "La commande « tailscale » est introuvable.",
                        f"Installez Tailscale depuis {URL_TELECHARGEMENT}, connectez-le, puis "
                        "revenez ici.",
                    )
                ],
            )
        return self._executer([executable, *arguments], delai)

    # --- État ------------------------------------------------------------------------------

    def etat(self) -> EtatTailscale:
        if self.executable is None:
            return EtatTailscale("absent")
        resultat = self._lancer("status", "--json")
        donnees = _premier_objet_json(resultat.stdout or "")
        if donnees is None:
            return EtatTailscale(
                "injoignable",
                installe=True,
                detail=((resultat.stderr or resultat.stdout or "").strip()[:500] or None),
            )
        moi = donnees.get("Self") or {}
        nom = str(moi.get("DNSName") or "").rstrip(".").lower() or None
        domaines = [str(d).rstrip(".").lower() for d in donnees.get("CertDomains") or []]
        tailnet = (donnees.get("CurrentTailnet") or {}).get("Name") or None
        backend = str(donnees.get("BackendState") or "")
        etat = {
            "Running": "actif",
            "NeedsLogin": "connexion",
            "NeedsMachineAuth": "connexion",
            "Stopped": "arrete",
        }.get(backend, "injoignable" if backend in {"", "NoState"} else "arrete")
        return EtatTailscale(
            etat,
            installe=True,
            nom=nom if etat == "actif" else None,
            adresses=[str(a) for a in moi.get("TailscaleIPs") or []],
            https=bool(nom) and nom in domaines,
            tailnet=tailnet,
            lien_connexion=str(donnees.get("AuthURL") or "") or None,
        )

    def connexion(self) -> str | None:
        """Démarre la connexion au tailnet ; rend le lien à ouvrir (navigateur ou QR code)."""
        executable = self.executable
        if executable is None:
            self._lancer("version")  # lève l'erreur expliquée
            return None
        lien = self._connecter([executable, "login", "--json", "--timeout=15m"], DELAI_LIEN_S)
        if lien:
            return lien
        # Repli : certains tailscaled donnent le lien par l'état plutôt que sur la sortie.
        return self.etat().lien_connexion

    # --- Publication ``serve`` ---------------------------------------------------------------

    def config_serve(self) -> dict[str, Any]:
        resultat = self._lancer("serve", "status", "--json")
        return _premier_objet_json(resultat.stdout or "") or {}

    def servir(self, cible: str) -> subprocess.CompletedProcess[str]:
        """Publie ``cible`` en HTTPS sur le port 443, dans le tailnet seulement."""
        return self._lancer(
            "serve", "--bg", "--yes", f"--https={PORT_HTTPS}", cible, delai=DELAI_PUBLICATION_S
        )

    def arreter_service(self) -> subprocess.CompletedProcess[str]:
        return self._lancer("serve", "--yes", f"--https={PORT_HTTPS}", "off")


# --- Lecture de la configuration ``serve`` -----------------------------------------------------


def _cle(nom: str) -> str:
    return f"{nom}:{PORT_HTTPS}"


def cible_publiee(config: dict[str, Any], nom: str) -> str | None:
    """Mandataire publié à la racine de ``https://nom/``, s'il y en a un."""
    web = (config.get("Web") or {}).get(_cle(nom)) or {}
    racine = (web.get("Handlers") or {}).get("/") or {}
    proxy = racine.get("Proxy")
    if isinstance(proxy, str) and proxy:
        return proxy.rstrip("/")
    if racine:
        return "(autre contenu)"
    return None


def funnel_ouvert(config: dict[str, Any], nom: str) -> bool:
    """``funnel`` ouvre ``https://nom/`` à tout Internet : refusé pour Estran."""
    return bool((config.get("AllowFunnel") or {}).get(_cle(nom)))


def _explication_sortie(texte: str) -> list[tuple[str, str]]:
    bas = texte.lower()
    causes: list[tuple[str, str]] = []
    if "access denied" in bas or "permission denied" in bas or "operator" in bas:
        causes.append(
            (
                "Le service Tailscale refuse les commandes de ce compte (Linux).",
                "Autorisez ce compte une fois, dans un terminal : sudo tailscale set "
                "--operator=$USER",
            )
        )
    if "https" in bas and ("not enabled" in bas or "enable" in bas or "/f/" in bas):
        causes.append(
            (
                "Les certificats HTTPS ne sont pas activés pour ce tailnet.",
                f"Dans la console Tailscale ({URL_ADMIN_DNS}), activez MagicDNS puis « HTTPS "
                "Certificates », puis réessayez.",
            )
        )
    if "serve" in bas and ("not enabled" in bas or "/f/serve" in bas):
        causes.append(
            (
                "La fonction « Serve » n'est pas encore autorisée pour ce tailnet.",
                "Ouvrez le lien affiché dans le détail ci-dessous et validez, puis réessayez.",
            )
        )
    if not causes:
        causes.append(
            (
                "Tailscale a refusé la publication.",
                "Lisez le détail ci-dessous ; « tailscale serve status » dans un terminal montre "
                "la configuration actuelle.",
            )
        )
    return causes


# --- Accès depuis le téléphone -----------------------------------------------------------------


class AccesTelephone:
    """Publication de l'interface dans le tailnet, notée dans ``<racine>/telephone.json``."""

    def __init__(
        self,
        racine: Path,
        client: ClientTailscale | None = None,
        *,
        comptes: Sequence[str] = (),
        horloge: Callable[[], float] = time.time,
    ) -> None:
        self.fichier = Path(racine) / FICHIER
        self.client = client or ClientTailscale()
        #: Comptes Tailscale admis (vide : tout compte du tailnet ; le mot de passe reste exigé).
        self.comptes = frozenset(c.strip().lower() for c in comptes if c.strip())
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._lien_connexion: str | None = None
        self._note = self._lire()

    # --- Fichier de suivi --------------------------------------------------------------------

    def _lire(self) -> dict[str, Any] | None:
        try:
            contenu = json.loads(self.fichier.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(contenu, dict) or not isinstance(contenu.get("nom"), str):
            return None
        return contenu

    def _ecrire(self, note: dict[str, Any] | None) -> None:
        self._note = note
        if note is None:
            with contextlib.suppress(OSError):
                self.fichier.unlink(missing_ok=True)
            return
        self.fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = self.fichier.with_suffix(".tmp")
        temporaire.write_text(json.dumps(note, ensure_ascii=False, indent=2) + "\n", "utf-8")
        temporaire.replace(self.fichier)

    @property
    def nom_publie(self) -> str | None:
        """Nom ``<machine>.<tailnet>.ts.net`` sous lequel l'interface est publiée, s'il y en a."""
        note = self._note
        return note["nom"] if note else None

    @property
    def lien_connexion(self) -> str | None:
        return self._lien_connexion

    def compte_admis(self, login: str | None) -> bool:
        if not self.comptes:
            return True
        return bool(login) and login.strip().lower() in self.comptes  # type: ignore[union-attr]

    # --- État pour l'assistant ---------------------------------------------------------------

    def etat(self, port: int | None, refus_securite: str | None) -> dict[str, Any]:
        """Étapes de l'assistant, de l'installation de Tailscale à l'adresse à scanner."""
        try:
            ts = self.client.etat()
        except ErreurTailscale as exc:
            ts = EtatTailscale("injoignable", installe=True, detail=exc.message)
        if ts.etat == "actif":
            self._lien_connexion = None
        elif ts.lien_connexion:
            self._lien_connexion = ts.lien_connexion
        note = self._note
        publication: dict[str, Any] = {"active": False}
        if note is not None:
            publication = {
                "active": True,
                "nom": note["nom"],
                "url": f"https://{note['nom']}/",
                "port": note.get("port"),
                "depuis": note.get("cree_le"),
            }
        if ts.etat == "actif" and ts.nom:
            try:
                config = self.client.config_serve()
            except ErreurTailscale:
                config = {}
            cible = cible_publiee(config, ts.nom)
            attendue = f"http://127.0.0.1:{port}" if port else None
            publication["funnel"] = funnel_ouvert(config, ts.nom)
            publication["occupee"] = bool(cible) and cible != (note or {}).get("cible")
            publication["a_jour"] = bool(note) and cible == attendue
            publication["cible_actuelle"] = cible
        etapes = [
            {"id": "installer", "fait": ts.installe},
            {"id": "connecter", "fait": ts.etat == "actif"},
            {"id": "https", "fait": ts.etat == "actif" and ts.https},
            {"id": "securite", "fait": refus_securite is None},
            {"id": "publier", "fait": bool(publication.get("a_jour"))},
        ]
        return {
            "tailscale": ts.vers_dict() | {"lien_connexion": self._lien_connexion},
            "publication": publication,
            "securite": {"pret": refus_securite is None, "raison": refus_securite},
            "comptes": sorted(self.comptes),
            "etapes": etapes,
            "liens": {"telechargement": URL_TELECHARGEMENT, "admin_dns": URL_ADMIN_DNS},
        }

    def connecter(self) -> str | None:
        lien = self.client.connexion()
        self._lien_connexion = lien
        return lien

    # --- Publier, retirer --------------------------------------------------------------------

    def activer(self, port: int, refus_securite: str | None) -> dict[str, Any]:
        if refus_securite is not None:
            raise ErreurTailscale(
                "Accès depuis le téléphone refusé : l'interface doit d'abord être protégée.",
                [(refus_securite, "Corrigez ce point sur la machine, puis réessayez.")],
                statut=409,
            )
        with self._verrou:
            ts = self.client.etat()
            if ts.etat != "actif" or not ts.nom:
                raise ErreurTailscale(
                    "Cette machine n'est pas connectée à Tailscale.",
                    [
                        (
                            "La connexion au tailnet n'est pas faite ou a expiré.",
                            "Suivez l'étape « Connecter cette machine » de l'assistant.",
                        )
                    ],
                    ts.detail,
                )
            if not ts.https:
                raise ErreurTailscale(
                    "Les certificats HTTPS ne sont pas activés pour ce tailnet.",
                    [
                        (
                            "Sans certificat, le téléphone ne pourrait pas joindre Estran en "
                            "HTTPS ni utiliser une clé d'accès.",
                            f"Dans la console Tailscale ({URL_ADMIN_DNS}), activez MagicDNS et "
                            "« HTTPS Certificates », puis réessayez.",
                        )
                    ],
                )
            nom = ts.nom
            cible = f"http://127.0.0.1:{port}"
            config = self.client.config_serve()
            if funnel_ouvert(config, nom):
                raise ErreurTailscale(
                    "Une publication sur Internet (Tailscale Funnel) est ouverte sur cette "
                    "adresse : Estran refuse de s'y ajouter.",
                    [
                        (
                            "« tailscale funnel » rend l'adresse joignable depuis tout Internet.",
                            "Fermez-la (tailscale funnel --https=443 off) si vous ne l'utilisez "
                            "pas, puis réessayez.",
                        )
                    ],
                )
            actuelle = cible_publiee(config, nom)
            note = self._note
            if actuelle and actuelle != cible and actuelle != (note or {}).get("cible"):
                raise ErreurTailscale(
                    f"https://{nom}/ publie déjà autre chose ({actuelle}).",
                    [
                        (
                            "Une autre application utilise la publication Tailscale de cette "
                            "machine sur le port 443.",
                            "Estran ne la remplace pas : retirez-la vous-même (tailscale serve "
                            "--https=443 off) si elle ne sert plus, puis réessayez.",
                        )
                    ],
                )
            if actuelle != cible:
                resultat = self.client.servir(cible)
                config = self.client.config_serve()
                if cible_publiee(config, nom) != cible:
                    sortie = f"{resultat.stdout}\n{resultat.stderr}".strip()
                    raise ErreurTailscale(
                        "Tailscale n'a pas publié l'interface.",
                        _explication_sortie(sortie),
                        sortie[:1000] or None,
                    )
            self._ecrire(
                {
                    "nom": nom,
                    "cible": cible,
                    "port": port,
                    "cree_le": (note or {}).get("cree_le")
                    or datetime.fromtimestamp(self._horloge(), UTC).isoformat(timespec="seconds"),
                }
            )
            return {"url": f"https://{nom}/", "nom": nom}

    def retirer(self) -> dict[str, Any]:
        """Retire la publication d'Estran, et seulement elle."""
        with self._verrou:
            note = self._note
            if note is None:
                return {"retiree": False, "laissee": False}
            laissee = False
            try:
                config = self.client.config_serve()
            except ErreurTailscale:
                config = {}
            actuelle = cible_publiee(config, note["nom"])
            if actuelle == note.get("cible"):
                resultat = self.client.arreter_service()
                if cible_publiee(self.client.config_serve(), note["nom"]) == note.get("cible"):
                    sortie = f"{resultat.stdout}\n{resultat.stderr}".strip()
                    raise ErreurTailscale(
                        "Tailscale n'a pas retiré la publication.",
                        _explication_sortie(sortie),
                        sortie[:1000] or None,
                    )
            elif actuelle:
                laissee = True  # modifiée depuis par quelqu'un d'autre : on n'y touche pas
            self._ecrire(None)
            return {"retiree": not laissee, "laissee": laissee}

    def realigner(self, port: int) -> bool:
        """Au lancement : le port a changé (port occupé) ; republier vers le nouveau.

        Ne touche à rien si la publication a été modifiée ou retirée hors d'Estran. Rend vrai
        si une republication a eu lieu.
        """
        note = self._note
        if note is None or note.get("port") == port:
            return False
        with self._verrou:
            try:
                ts = self.client.etat()
                if ts.etat != "actif" or ts.nom != note["nom"]:
                    return False
                config = self.client.config_serve()
                if funnel_ouvert(config, note["nom"]):
                    return False
                if cible_publiee(config, note["nom"]) != note.get("cible"):
                    return False
                cible = f"http://127.0.0.1:{port}"
                self.client.servir(cible)
                if cible_publiee(self.client.config_serve(), note["nom"]) != cible:
                    return False
            except ErreurTailscale:
                return False
            self._ecrire(note | {"cible": cible, "port": port})
            return True
