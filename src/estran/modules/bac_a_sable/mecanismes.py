"""Implémentations du contrat BacASable, une par mécanisme d'isolation (ADR 0024).

Toutes partagent :class:`BacBase` : dossier de travail (persistant ou jetable), limites,
sortie bornée, récupération de fichiers et mandataire filtrant pour la liste blanche de
domaines. Chacune ne fait que construire la ligne de commande qui isole.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import os
import shutil
import sys
import tempfile
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar

from estran.core.bac_a_sable import DemandeBac, Mecanisme, lire_demande
from estran.core.evenements import signaler
from estran.core.outils import LimitesBac
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.modules.bac_a_sable.mandataire import PORTS_AUTORISES, MandataireFiltrant
from estran.modules.bac_a_sable.processus import (
    LimitesPosix,
    ResultatProcessus,
    lancer,
    taille_dossier,
)

__all__ = [
    "BacBase",
    "BacBubblewrap",
    "BacConteneur",
    "BacRestreint",
    "BacSandboxExec",
    "BacWSL",
]

Mo = 1024 * 1024
#: Port du relais interne d'un bac bubblewrap vers le mandataire (socket Unix).
PORT_RELAIS = 3128
RESEAU_CONTENEUR = "estran-bac"

# Relais lancé dans le bac bubblewrap (sans réseau) : TCP 127.0.0.1:3128 → socket Unix du
# mandataire, puis la commande. Python seul, sans dépendance.
RELAIS = r"""
import socket, subprocess, sys, threading
def pomper(a, b):
    try:
        while (d := a.recv(65536)):
            b.sendall(d)
    except OSError:
        pass
    finally:
        try: b.shutdown(socket.SHUT_WR)
        except OSError: pass
def servir(ecoute):
    while True:
        client, _ = ecoute.accept()
        amont = socket.socket(socket.AF_UNIX); amont.connect("/run/estran/mandataire.sock")
        for a, b in ((client, amont), (amont, client)):
            threading.Thread(target=pomper, args=(a, b), daemon=True).start()
e = socket.socket(); e.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
e.bind(("127.0.0.1", PORT)); e.listen(64)
threading.Thread(target=servir, args=(e,), daemon=True).start()
sys.exit(subprocess.call(sys.argv[1:]))
""".replace("PORT", str(PORT_RELAIS))


@dataclass
class _Bac:
    id: str
    demande: DemandeBac
    dossier: Path
    jetable: bool
    mandataire: MandataireFiltrant | None = None
    socket_unix: Path | None = None
    executions: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Lancement:
    argv: list[str]
    env: dict[str, str] | None
    dossier: Path | None
    limites: LimitesPosix | None = None
    a_l_expiration: Callable[[], Awaitable[None]] | None = None


def _env_minimal() -> dict[str, str]:
    """Variables gardées hors du bac : aucune donnée de l'utilisateur, aucun secret."""
    garder = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "TZ")
    env = {k: v for k, v in os.environ.items() if k.upper() in garder}
    env["PATH"] = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    return env


def _processus_de_l_utilisateur() -> int | None:
    """Processus déjà lancés par l'utilisateur (Linux), pour borner RLIMIT_NPROC."""
    if not sys.platform.startswith("linux"):
        return None
    uid = os.getuid()
    total = 0
    for entree in Path("/proc").iterdir():
        if entree.name.isdigit():
            with contextlib.suppress(OSError):
                if entree.stat().st_uid == uid:
                    total += 1
    return total


class BacBase:
    """Socle commun ; une sous-classe fournit :meth:`_lancement`."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"BacASable": "0.2.0"}
    MECANISME: ClassVar[Mecanisme]
    #: Le dossier de travail est vu à ``/travail`` et les montages à ``/dossiers/<nom>``.
    CHEMINS_VIRTUELS: ClassVar[bool] = True

    def __init__(self, racine: Path, limites: LimitesBac | None = None) -> None:
        self.racine = racine
        self.limites = limites or LimitesBac()
        #: Ports permis au mandataire (``bac_a_sable.ports``) ; 80 et 443 par défaut.
        self.ports_autorises: frozenset[int] = PORTS_AUTORISES
        self._mecanisme: Mecanisme = type(self).MECANISME
        self._bacs: dict[str, _Bac] = {}

    @property
    def mecanisme(self) -> str:
        return self._mecanisme.value

    @property
    def isolation_forte(self) -> bool:
        return self._mecanisme.isolation_forte

    # --- Contrat ---------------------------------------------------------------------------

    async def preparer(self, limites: dict[str, Any]) -> str:
        demande = lire_demande(limites, self.limites)
        id_bac = uuid.uuid4().hex[:16]
        if demande.travail is not None and self._garde_le_travail():
            dossier, jetable = demande.travail, False
        else:
            dossier, jetable = self.racine / "bacs" / id_bac, True
        dossier.mkdir(parents=True, exist_ok=True)
        bac = _Bac(id_bac, demande, dossier.resolve(), jetable)
        try:
            await self._ouvrir(bac)
        except BaseException:
            await self._fermer(bac)
            raise
        self._bacs[id_bac] = bac
        signaler("bac.preparer", mecanisme=self.mecanisme, reseau=len(demande.reseau))
        return id_bac

    async def executer(self, id_bac: str, commande: list[str]) -> dict[str, Any]:
        if not commande:
            raise ErreurPermanente("Commande vide.")
        bac = self._bac(id_bac)
        bac.executions += 1
        lancement = await self._lancement(bac, list(commande))
        limites = bac.demande.limites
        resultat: ResultatProcessus = await lancer(
            lancement.argv,
            dossier=lancement.dossier,
            env=lancement.env,
            duree_s=limites.duree_s,
            sortie_max=limites.sortie_ko * 1024,
            limites=lancement.limites,
            a_l_expiration=lancement.a_l_expiration,
        )
        plafond = limites.disque_mo * Mo
        disque = await asyncio.to_thread(taille_dossier, bac.dossier, plafond)
        signaler(
            "bac.executer", mecanisme=self.mecanisme, code=resultat.code,
            duree_s=resultat.duree_s, delai_depasse=resultat.delai_depasse,
        )  # fmt: skip
        return {
            "code": resultat.code,
            "sortie": resultat.sortie,
            "erreurs": resultat.erreurs,
            "duree_s": resultat.duree_s,
            "delai_depasse": resultat.delai_depasse,
            "tronque": resultat.tronque,
            "disque_depasse": disque > plafond,
            "mecanisme": self.mecanisme,
        }

    async def recuperer(self, id_bac: str, chemin: str) -> bytes:
        bac = self._bac(id_bac)
        relatif = chemin.replace("\\", "/")
        if relatif == "/travail" or relatif.startswith("/travail/"):
            relatif = relatif[len("/travail") :]
        cible = (bac.dossier / relatif.lstrip("/")).resolve()
        if not cible.is_relative_to(bac.dossier):
            raise ErreurPermanente(f"« {chemin} » est hors du dossier du bac.")
        return await asyncio.to_thread(cible.read_bytes)

    async def detruire(self, id_bac: str) -> None:
        bac = self._bacs.pop(id_bac, None)
        if bac is None:
            return
        await self._fermer(bac)
        if bac.jetable:
            await asyncio.to_thread(shutil.rmtree, bac.dossier, True)

    # --- Pour les outils -------------------------------------------------------------------

    def dossier_vu(self, id_bac: str) -> str:
        """Dossier de travail tel que la commande le voit."""
        return "/travail" if self.CHEMINS_VIRTUELS else str(self._bac(id_bac).dossier)

    def montages_vus(self, id_bac: str) -> dict[str, str]:
        bac = self._bac(id_bac)
        return {
            m.nom: (m.cible if self.CHEMINS_VIRTUELS else str(m.source))
            for m in bac.demande.montages
        }

    def dossier_hote(self, id_bac: str) -> Path:
        return self._bac(id_bac).dossier

    # --- Crochets --------------------------------------------------------------------------

    def _garde_le_travail(self) -> bool:
        return True

    async def _ouvrir(self, bac: _Bac) -> None:
        if bac.demande.reseau:
            bac.mandataire = MandataireFiltrant(
                bac.demande.reseau, await self._hote_mandataire(),
                ports_autorises=self.ports_autorises,
            )  # fmt: skip
            try:
                await bac.mandataire.demarrer()
            except OSError as exc:
                raise ErreurConfiguration(
                    f"Mandataire filtrant impossible à démarrer sur {bac.mandataire.hote} "
                    f"({exc}). Avec Podman sans privilèges, la liste blanche de domaines "
                    "n'est pas encore prise en charge : utiliser Docker ou retirer la liste."
                ) from exc

    async def _hote_mandataire(self) -> str:
        return "127.0.0.1"

    async def _fermer(self, bac: _Bac) -> None:
        if bac.mandataire is not None:
            await bac.mandataire.arreter()
        if bac.socket_unix is not None:
            with contextlib.suppress(OSError):
                bac.socket_unix.unlink()
            with contextlib.suppress(OSError):
                bac.socket_unix.parent.rmdir()

    async def _lancement(self, bac: _Bac, commande: list[str]) -> _Lancement:
        raise NotImplementedError

    def _bac(self, id_bac: str) -> _Bac:
        try:
            return self._bacs[id_bac]
        except KeyError:
            raise ErreurPermanente(f"Bac à sable inconnu ou détruit : {id_bac}.") from None

    def _limites_posix(self, limites: LimitesBac, memoire: bool = True) -> LimitesPosix | None:
        if sys.platform == "win32":
            return None
        deja = _processus_de_l_utilisateur()
        return LimitesPosix(
            memoire_octets=limites.memoire_mo * Mo if memoire else None,
            cpu_s=math.ceil(limites.duree_s * max(1.0, limites.cpu)) + 1,
            fichier_octets=limites.disque_mo * Mo,
            processus=deja + limites.processus if deja is not None else None,
        )


# --- Conteneurs ----------------------------------------------------------------------------


class BacConteneur(BacBase):
    """Podman (sans privilèges) ou Docker : le mécanisme préféré partout."""

    MECANISME = Mecanisme.DOCKER

    def __init__(
        self,
        racine: Path,
        limites: LimitesBac | None = None,
        *,
        image: str,
        moteur: str = "docker",
        executable: str | None = None,
        delai_telechargement_s: float = 900,
    ) -> None:
        super().__init__(racine, limites)
        self.moteur = moteur
        self._mecanisme = Mecanisme(moteur)
        self.executable = executable or shutil.which(moteur) or moteur
        self.image = image
        self._delai_telechargement_s = delai_telechargement_s
        self._image_prete = False
        self._passerelle: str | None = None

    async def _commande(self, *args: str, delai_s: float = 60) -> ResultatProcessus:
        return await lancer(
            [self.executable, *args], dossier=None, env=None, duree_s=delai_s, sortie_max=65536
        )

    async def preparer_image(self) -> None:
        """Télécharge l'image une fois, hors des limites de l'exécution."""
        if self._image_prete:
            return
        present = await self._commande("image", "inspect", self.image)
        if present.code != 0:
            signaler("bac.image", image=self.image)
            tire = await self._commande("pull", self.image, delai_s=self._delai_telechargement_s)
            if tire.code != 0:
                raise ErreurConfiguration(
                    f"Image du bac à sable indisponible ({self.image}) : {tire.erreurs.strip()}"
                )
        self._image_prete = True

    async def _hote_mandataire(self) -> str:
        """Passerelle du réseau interne ``estran-bac`` : seul hôte joignable du conteneur."""
        if self._passerelle is None:
            self._passerelle = await self._reseau_interne()
        return self._passerelle

    async def _reseau_interne(self) -> str:
        gabarit = (
            "{{range .Subnets}}{{.Gateway}}{{end}}"
            if self.moteur == "podman"
            else "{{range .IPAM.Config}}{{.Gateway}}{{end}}"
        )
        for essai in range(2):
            vu = await self._commande("network", "inspect", RESEAU_CONTENEUR, "--format", gabarit)
            passerelle = vu.sortie.strip()
            if vu.code == 0 and passerelle:
                return passerelle
            if essai == 0:
                cree = await self._commande("network", "create", "--internal", RESEAU_CONTENEUR)
                if cree.code != 0 and "exist" not in cree.erreurs:
                    break
        raise ErreurConfiguration(
            f"Réseau interne « {RESEAU_CONTENEUR} » impossible à créer avec {self.moteur} : la "
            "liste blanche de domaines exige ce réseau. Retirer la liste ou vérifier le moteur."
        )

    async def _lancement(self, bac: _Bac, commande: list[str]) -> _Lancement:
        await self.preparer_image()
        limites = bac.demande.limites
        nom = f"estran-{bac.id}-{bac.executions}"
        argv = [
            self.executable, "run", "--rm", "--name", nom,
            "--memory", f"{limites.memoire_mo}m", "--memory-swap", f"{limites.memoire_mo}m",
            "--cpus", f"{limites.cpu:g}", "--pids-limit", str(limites.processus),
            "--read-only", "--tmpfs", f"/tmp:rw,size={limites.disque_mo}m,mode=1777",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--ulimit", f"fsize={limites.disque_mo * Mo}:{limites.disque_mo * Mo}",
            "--workdir", "/travail",
            "--env", "HOME=/travail", "--env", "PYTHONDONTWRITEBYTECODE=1",
            "--env", "PYTHONUNBUFFERED=1",
        ]  # fmt: skip
        if self.moteur == "podman":
            # Pas de réétiquetage SELinux des dossiers de l'utilisateur ; mêmes UID dedans.
            argv += ["--security-opt", "label=disable", "--userns=keep-id"]
        elif sys.platform.startswith("linux"):
            argv += ["--user", f"{os.getuid()}:{os.getgid()}"]
        argv += ["--volume", f"{bac.dossier}:/travail:rw"]
        for montage in bac.demande.montages:
            mode = "rw" if montage.ecriture else "ro"
            argv += ["--volume", f"{montage.source.resolve()}:{montage.cible}:{mode}"]
        for cle, valeur in bac.demande.env.items():
            argv += ["--env", f"{cle}={valeur}"]
        if bac.mandataire is not None:
            argv += ["--network", RESEAU_CONTENEUR]
            for cle, valeur in bac.mandataire.variables().items():
                argv += ["--env", f"{cle}={valeur}"]
        else:
            argv += ["--network", "none"]
        argv += [self.image, *commande]

        async def arreter() -> None:
            await self._commande("kill", nom, delai_s=15)

        return _Lancement(argv, None, None, None, arreter)


# --- bubblewrap (Linux, Raspberry Pi) -------------------------------------------------------


def _arguments_bubblewrap(
    bac: _Bac,
    traduire: Callable[[Path], str] = str,
    python: Path | None = None,
) -> list[str]:
    """Espace de noms vide : système en lecture seule, ni dossier personnel ni réseau."""
    args = [
        "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc",
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
    ]  # fmt: skip
    for nom in ("/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32"):
        args += (
            ["--symlink", f"usr{nom}", nom] if _est_lien_usr(nom) else ["--ro-bind-try", nom, nom]
        )
    if python is not None:
        # Cœur gelé (application de bureau, ADR 0044) : l'exécutable et ses bibliothèques
        # sont dans le dossier de l'exécutable, pas dans sys.base_prefix (_internal).
        gele = getattr(sys, "frozen", False)
        prefixe = Path(sys.executable if gele else sys.base_prefix).resolve()
        prefixe = prefixe.parent if gele else prefixe
        if not str(prefixe).startswith("/usr"):
            args += ["--ro-bind", traduire(prefixe), str(prefixe)]
    args += ["--bind", traduire(bac.dossier), "/travail", "--chdir", "/travail"]
    for montage in bac.demande.montages:
        option = "--bind" if montage.ecriture else "--ro-bind"
        args += [option, traduire(montage.source.resolve()), montage.cible]
    variables = {
        "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/travail", "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", **bac.demande.env,
    }  # fmt: skip
    if bac.mandataire is not None:
        variables.update(bac.mandataire.variables("127.0.0.1", PORT_RELAIS))
    for cle, valeur in variables.items():
        args += ["--setenv", cle, valeur]
    return args


def _est_lien_usr(nom: str) -> bool:
    chemin = Path(nom)
    return chemin.is_symlink() and str(chemin.readlink()).lstrip("/").startswith("usr/")


def _python_relais() -> Path:
    """Interpréteur Python utilisable par le relais réseau Bubblewrap (y compris en mode gelé)."""
    if getattr(sys, "frozen", False):
        trouve = shutil.which("python3") or shutil.which("python")
        if not trouve:
            raise ErreurConfiguration(
                "Aucun interpréteur Python système trouvé pour le relais réseau Bubblewrap."
            )
        return Path(trouve).resolve()
    return Path(sys.executable).resolve()


class BacBubblewrap(BacBase):
    """Espaces de noms Linux sans privilèges (repli Linux et Raspberry Pi)."""

    MECANISME = Mecanisme.BUBBLEWRAP

    def __init__(
        self, racine: Path, limites: LimitesBac | None = None, *, executable: str | None = None
    ) -> None:
        super().__init__(racine, limites)
        self.executable = executable or shutil.which("bwrap") or "bwrap"

    async def _ouvrir(self, bac: _Bac) -> None:
        if not bac.demande.reseau:
            return
        # Sans réseau dans le bac : le mandataire écoute sur une socket Unix montée dedans,
        # et un relais interne la rend joignable en TCP local. Rien d'autre ne sort.
        dossier = Path(tempfile.mkdtemp(prefix="estran-mandataire-"))
        bac.socket_unix = dossier / "mandataire.sock"
        bac.mandataire = MandataireFiltrant(
            bac.demande.reseau, ports_autorises=self.ports_autorises
        )
        await bac.mandataire.demarrer(socket_unix=str(bac.socket_unix))

    async def _lancement(self, bac: _Bac, commande: list[str]) -> _Lancement:
        avec_relais = bac.socket_unix is not None
        python = _python_relais() if avec_relais else None
        args = _arguments_bubblewrap(bac, python=python)
        if bac.socket_unix is not None:
            assert python is not None
            args += ["--bind", str(bac.socket_unix), "/run/estran/mandataire.sock"]
            commande = [str(python), "-I", "-c", RELAIS, *commande]
        return _Lancement(
            [self.executable, *args, "--", *commande],
            _env_minimal(),
            None,
            self._limites_posix(bac.demande.limites),
        )


# --- WSL2 (Windows) --------------------------------------------------------------------------


def chemin_wsl(chemin: Path | str) -> str:
    """``C:\\Users\\x`` → ``/mnt/c/Users/x`` (montage automatique de WSL)."""
    texte = str(chemin).replace("\\", "/")
    if len(texte) >= 2 and texte[1] == ":":
        return str(PurePosixPath("/mnt", texte[0].lower(), texte[2:].lstrip("/")))
    return texte


class BacWSL(BacBase):
    """Windows : bubblewrap dans la distribution WSL2 par défaut."""

    MECANISME = Mecanisme.WSL

    def __init__(
        self, racine: Path, limites: LimitesBac | None = None, *, executable: str | None = None
    ) -> None:
        super().__init__(racine, limites)
        self.executable = executable or shutil.which("wsl.exe") or "wsl.exe"

    async def _ouvrir(self, bac: _Bac) -> None:
        if bac.demande.reseau:
            raise ErreurConfiguration(
                "La liste blanche de domaines n'est pas prise en charge par le bac WSL : "
                "installer Docker Desktop ou Podman, ou retirer la liste (réseau coupé)."
            )

    async def _lancement(self, bac: _Bac, commande: list[str]) -> _Lancement:
        limites = bac.demande.limites
        prlimit = [
            "prlimit", f"--as={limites.memoire_mo * Mo}", f"--fsize={limites.disque_mo * Mo}",
            f"--cpu={math.ceil(limites.duree_s * max(1.0, limites.cpu)) + 1}",
        ]  # fmt: skip
        args = _arguments_bubblewrap(bac, traduire=chemin_wsl)
        return _Lancement(
            [self.executable, "-e", *prlimit, "bwrap", *args, "--", *commande],
            _env_minimal(),
            None,
        )


# --- sandbox-exec (macOS) --------------------------------------------------------------------


def _chaine_sb(valeur: str) -> str:
    return '"' + valeur.replace("\\", "\\\\").replace('"', '\\"') + '"'


def profil_sandbox_exec(
    dossier: Path, montages: Sequence[tuple[Path, bool]], port_mandataire: int | None
) -> str:
    """Profil Seatbelt : écriture seulement dans le travail et les montages en écriture ;
    dossier personnel illisible hors d'eux ; réseau coupé sauf vers le mandataire local."""
    maison = Path.home().resolve()
    lecture = [dossier, *(m for m, _ in montages)]
    ecriture = [dossier, *(m for m, e in montages if e)]
    regles = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        '(allow network* (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))',
        f"(deny file-read* (subpath {_chaine_sb(str(maison))}))",
        "(allow file-read* " + " ".join(f"(subpath {_chaine_sb(str(p))})" for p in lecture) + ")",
        "(deny file-write*)",
        "(allow file-write* "
        + " ".join(f"(subpath {_chaine_sb(str(p))})" for p in ecriture)
        + ' (subpath "/private/tmp") (subpath "/private/var/folders") (literal "/dev/null"))',
    ]
    if port_mandataire is not None:
        regles.append(f'(allow network-outbound (remote ip "localhost:{port_mandataire}"))')
    return "\n".join(regles)


class BacSandboxExec(BacBase):
    """macOS sans moteur de conteneurs : profil ``sandbox-exec`` du système."""

    MECANISME = Mecanisme.SANDBOX_EXEC
    CHEMINS_VIRTUELS = False

    async def _lancement(self, bac: _Bac, commande: list[str]) -> _Lancement:
        port = bac.mandataire.port if bac.mandataire is not None else None
        profil = profil_sandbox_exec(
            bac.dossier, [(m.source.resolve(), m.ecriture) for m in bac.demande.montages], port
        )
        env = {**_env_minimal(), "HOME": str(bac.dossier), "TMPDIR": "/private/tmp"}
        env.update(bac.demande.env)
        if bac.mandataire is not None:
            env.update(bac.mandataire.variables())
        return _Lancement(
            ["sandbox-exec", "-p", profil, *commande],
            env,
            bac.dossier,
            self._limites_posix(bac.demande.limites, memoire=False),
        )


# --- Mode restreint --------------------------------------------------------------------------


class BacRestreint(BacBase):
    """Dernier recours : dossier jetable, environnement vidé, délai et mémoire limités.

    N'isole ni les fichiers ni le réseau : chaque exécution exige l'approbation du
    propriétaire (``isolation_forte`` faux). Les montages ne sont pas fournis.
    """

    MECANISME = Mecanisme.RESTREINT
    CHEMINS_VIRTUELS = False

    def _garde_le_travail(self) -> bool:
        return False

    async def _lancement(self, bac: _Bac, commande: list[str]) -> _Lancement:
        env = _env_minimal()
        env.update(
            {"HOME": str(bac.dossier), "USERPROFILE": str(bac.dossier), "TMP": str(bac.dossier),
             "TEMP": str(bac.dossier), "TMPDIR": str(bac.dossier)}
        )  # fmt: skip
        env.update(bac.demande.env)
        if bac.mandataire is not None:
            env.update(bac.mandataire.variables())
        if commande and commande[0] in ("python", "python3"):
            commande = [sys.executable, "-I", *commande[1:]]
        return _Lancement(commande, env, bac.dossier, self._limites_posix(bac.demande.limites))

    def montages_vus(self, id_bac: str) -> dict[str, str]:
        return {}
