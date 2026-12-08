"""Démarrage automatique d'Estran avec la machine (EF-PLT-03, spécifications techniques 11.1).

Une méthode par système :

- Linux : service systemd utilisateur, avec la persistance de session (« linger ») pour
  démarrer dès l'allumage, sans attendre l'ouverture de session ;
- Raspberry Pi et VPS : le même service utilisateur, ou un service systemd système
  (``mode="systeme"``, droits administrateur) qui garde ses données dans ``/var/lib/estran`` ;
- macOS : LaunchAgent utilisateur ;
- Windows : tâche planifiée à l'ouverture de session, avec repli sur la clé « Run » du
  registre de l'utilisateur si le planificateur refuse la création.

Le module se découpe en deux temps. ``planifier_*`` calcule, sans rien toucher, les fichiers à
écrire et les commandes à lancer : c'est testable sur n'importe quel système et c'est ce
qu'affiche ``estran demarrage installer --simuler``. ``appliquer`` exécute ensuite un plan.
"""

from __future__ import annotations

import getpass
import os
import plistlib
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Literal
from xml.sax.saxutils import escape

from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente

__all__ = [
    "ETIQUETTE_MACOS",
    "NOM_SERVICE",
    "Commande",
    "Executeur",
    "FichierService",
    "Mode",
    "PlanDemarrage",
    "appliquer",
    "executer_commande",
    "planifier_installation",
    "planifier_retrait",
]

NOM_SERVICE = "estran"
NOM_TACHE_WINDOWS = "Estran"
ETIQUETTE_MACOS = "io.github.guiguigeek.estran"
DESCRIPTION = "Estran, agent harnais autonome"
DOSSIER_SYSTEME = "/var/lib/estran"
CLE_RUN_WINDOWS = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"

#: Délai laissé au superviseur pour s'arrêter proprement (ET-ARC-03).
DELAI_ARRET_S = 60
#: Délai avant relance après un arrêt anormal.
DELAI_RELANCE_S = 10

Mode = Literal["utilisateur", "systeme"]
SYSTEMES = ("windows", "macos", "linux", "raspberrypi")


@dataclass(frozen=True)
class Commande:
    """Une commande système du plan."""

    arguments: tuple[str, ...]
    description: str
    #: Un échec n'interrompt pas le plan (ex. arrêter un service qui ne tourne pas).
    optionnelle: bool = False


@dataclass(frozen=True)
class FichierService:
    chemin: Path
    contenu: bytes

    def texte(self) -> str:
        if self.contenu.startswith(b"\xff\xfe"):
            return self.contenu.decode("utf-16")
        return self.contenu.decode("utf-8")


@dataclass(frozen=True)
class PlanDemarrage:
    """Ce qu'il faut faire pour installer ou retirer le démarrage automatique."""

    systeme: str
    mode: Mode
    methode: str
    fichiers: tuple[FichierService, ...] = ()
    commandes: tuple[Commande, ...] = ()
    #: Fichiers à supprimer après les commandes (retrait).
    a_supprimer: tuple[Path, ...] = ()
    #: Le démarrage automatique est en place si l'une de ces commandes renvoie 0.
    verifications: tuple[Commande, ...] = ()
    remarques: tuple[str, ...] = ()
    #: Plan à appliquer si celui-ci échoue (Windows : clé Run du registre).
    repli: PlanDemarrage | None = None
    dossiers: tuple[Path, ...] = field(default=())

    def decrire(self) -> str:
        """Description lisible du plan, pour la simulation et les journaux."""
        lignes = [f"Système : {self.systeme} ; méthode : {self.methode} ; mode : {self.mode}"]
        for dossier in self.dossiers:
            lignes.append(f"\nDossier créé : {dossier}")
        for fichier in self.fichiers:
            lignes.append(f"\nFichier écrit : {fichier.chemin}")
            lignes.append(fichier.texte().rstrip())
        for chemin in self.a_supprimer:
            lignes.append(f"\nFichier supprimé : {chemin}")
        if self.commandes:
            lignes.append("\nCommandes :")
            for commande in self.commandes:
                suffixe = " (facultative)" if commande.optionnelle else ""
                ligne = subprocess.list2cmdline(commande.arguments)
                lignes.append(f"  {ligne}    # {commande.description}{suffixe}")
        for remarque in self.remarques:
            lignes.append(f"\nÀ savoir : {remarque}")
        if self.repli is not None:
            lignes.append("\nEn cas d'échec, repli sur :")
            lignes.append(self.repli.decrire())
        return "\n".join(lignes)


Executeur = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def executer_commande(arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Exécuteur réel : pas de shell, sortie capturée, délai borné."""
    try:
        return subprocess.run(
            list(arguments),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(list(arguments), 127, "", str(exc))


# --------------------------------------------------------------------------------------------
# Contexte : utilisateur, dossiers personnels


def _accueil(env: Mapping[str, str]) -> Path:
    return Path(env.get("HOME") or env.get("USERPROFILE") or Path.home())


def _utilisateur(env: Mapping[str, str]) -> str:
    # Sous sudo, le service système doit tourner sous le compte qui a lancé la commande.
    nom = env.get("SUDO_USER") or env.get("USER") or env.get("LOGNAME") or env.get("USERNAME")
    if not nom:
        try:
            nom = getpass.getuser()
        except (OSError, KeyError):
            nom = ""
    if not nom:
        raise ErreurConfiguration(
            "Impossible de déterminer l'utilisateur courant : définir la variable USER."
        )
    return nom


def _uid(env: Mapping[str, str]) -> int:
    if "ESTRAN_UID" in env:  # pour les tests et les cas particuliers
        return int(env["ESTRAN_UID"])
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        raise ErreurConfiguration("Identifiant d'utilisateur introuvable sur ce système.")
    return int(getuid())


def _verifier(systeme: str, mode: Mode, commande: Sequence[str] | None) -> None:
    if systeme not in SYSTEMES:
        raise ErreurConfiguration(f"Démarrage automatique non pris en charge sur « {systeme} ».")
    if mode == "systeme" and systeme not in ("linux", "raspberrypi"):
        raise ErreurConfiguration(
            "Le mode « systeme » (service systemd système) n'existe que sous Linux et "
            "Raspberry Pi. Sous Windows et macOS, utiliser le mode « utilisateur »."
        )
    if commande is not None and (not commande or not commande[0]):
        raise ErreurConfiguration("La commande à lancer au démarrage est vide.")


# --------------------------------------------------------------------------------------------
# Linux et Raspberry Pi : systemd


def _echapper_systemd(argument: str) -> str:
    """Un argument d'ExecStart : guillemets et échappements C, ``%`` et ``$`` doublés."""
    texte = argument.replace("%", "%%").replace("$", "$$")
    if texte and not any(c in texte for c in " \t\"'\\;"):
        return texte
    texte = texte.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{texte}"'


def _chemin_systemd(chemin: Path | str) -> str:
    """Valeur de chemin (WorkingDirectory) : seuls les spécificateurs ``%`` sont à doubler."""
    return str(chemin).replace("%", "%%")


def unite_systemd(
    commande: Sequence[str], dossier_travail: Path | str, mode: Mode, utilisateur: str
) -> str:
    """Contenu du fichier ``estran.service``."""
    exec_start = " ".join(_echapper_systemd(a) for a in commande)
    unite = [
        "# Généré par « estran demarrage installer » : ne pas modifier à la main.",
        "[Unit]",
        f"Description={DESCRIPTION}",
        "Documentation=https://github.com/GuiguiGeek/agentEstran",
        # Pas de limite de relances : Estran doit tourner 24 h/24 (EF-QUA-01).
        "StartLimitIntervalSec=0",
    ]
    if mode == "systeme":
        unite += ["After=network-online.target", "Wants=network-online.target"]
    service = [
        "",
        "[Service]",
        "Type=simple",
        f"ExecStart={exec_start}",
        f"WorkingDirectory={_chemin_systemd(dossier_travail)}",
        "Environment=PYTHONUTF8=1",
        "Restart=on-failure",
        f"RestartSec={DELAI_RELANCE_S}",
        # Arrêt propre : SIGTERM au superviseur, qui termine ses agents (ET-ARC-03).
        "KillMode=mixed",
        f"TimeoutStopSec={DELAI_ARRET_S}",
    ]
    if mode == "systeme":
        service += [
            f"User={utilisateur}",
            "StateDirectory=estran",
            f"Environment=ESTRAN_DOSSIER_DONNEES={DOSSIER_SYSTEME}",
        ]
    cible = "multi-user.target" if mode == "systeme" else "default.target"
    installation = ["", "[Install]", f"WantedBy={cible}", ""]
    return "\n".join(unite + service + installation)


def _fichier_unite(mode: Mode, env: Mapping[str, str]) -> Path:
    if mode == "systeme":
        return Path("/etc/systemd/system") / f"{NOM_SERVICE}.service"
    xdg = env.get("XDG_CONFIG_HOME")
    racine = Path(xdg) if xdg else _accueil(env) / ".config"
    return racine / "systemd" / "user" / f"{NOM_SERVICE}.service"


def _systemctl(mode: Mode, *arguments: str) -> tuple[str, ...]:
    return ("systemctl", *(() if mode == "systeme" else ("--user",)), *arguments)


def _plan_systemd_installation(
    systeme: str, commande: Sequence[str], mode: Mode, env: Mapping[str, str], dossier: Path
) -> PlanDemarrage:
    utilisateur = _utilisateur(env)
    travail: Path | str = DOSSIER_SYSTEME if mode == "systeme" else dossier
    unite = FichierService(
        _fichier_unite(mode, env),
        unite_systemd(commande, travail, mode, utilisateur).encode("utf-8"),
    )
    service = f"{NOM_SERVICE}.service"
    commandes = [
        Commande(_systemctl(mode, "daemon-reload"), "relire les unités"),
        Commande(_systemctl(mode, "enable", service), "activer au démarrage"),
        Commande(_systemctl(mode, "restart", service), "démarrer maintenant"),
    ]
    remarques = []
    if mode == "utilisateur":
        # Sans « linger », un service utilisateur n'attend pas l'ouverture de session pour
        # démarrer : c'est ce qui permet de démarrer « avec la machine » (EF-PLT-03).
        commandes.append(
            Commande(
                ("loginctl", "enable-linger", utilisateur),
                "démarrer dès l'allumage, sans ouverture de session",
                optionnelle=True,
            )
        )
        remarques.append(
            "si « loginctl enable-linger » échoue, Estran ne démarrera qu'à l'ouverture de "
            f"session ; un administrateur peut lancer : sudo loginctl enable-linger {utilisateur}"
        )
        remarques.append(f"journal : journalctl --user -u {NOM_SERVICE}")
    else:
        remarques.append(f"données dans {DOSSIER_SYSTEME} ; journal : journalctl -u {NOM_SERVICE}")
    return PlanDemarrage(
        systeme=systeme,
        mode=mode,
        methode="service systemd " + ("système" if mode == "systeme" else "utilisateur"),
        fichiers=(unite,),
        dossiers=(() if mode == "systeme" else (dossier,)),
        commandes=tuple(commandes),
        verifications=(Commande(_systemctl(mode, "is-enabled", "--quiet", service), "état"),),
        remarques=tuple(remarques),
    )


def _plan_systemd_retrait(systeme: str, mode: Mode, env: Mapping[str, str]) -> PlanDemarrage:
    service = f"{NOM_SERVICE}.service"
    return PlanDemarrage(
        systeme=systeme,
        mode=mode,
        methode="service systemd " + ("système" if mode == "systeme" else "utilisateur"),
        commandes=(
            Commande(_systemctl(mode, "disable", "--now", service), "arrêter et désactiver", True),
        ),
        a_supprimer=(_fichier_unite(mode, env),),
        verifications=(Commande(_systemctl(mode, "is-enabled", "--quiet", service), "état"),),
    )


def _commande_rechargement(mode: Mode) -> Commande:
    return Commande(_systemctl(mode, "daemon-reload"), "relire les unités", optionnelle=True)


# --------------------------------------------------------------------------------------------
# macOS : LaunchAgent


def _fichier_plist(env: Mapping[str, str]) -> Path:
    return _accueil(env) / "Library" / "LaunchAgents" / f"{ETIQUETTE_MACOS}.plist"


def plist_launchagent(commande: Sequence[str], dossier_travail: Path, journaux: Path) -> bytes:
    """Contenu du LaunchAgent : lancé à l'ouverture de session, relancé après un crash."""
    donnees = {
        "Label": ETIQUETTE_MACOS,
        "ProgramArguments": list(commande),
        "WorkingDirectory": str(dossier_travail),
        "EnvironmentVariables": {"PYTHONUTF8": "1"},
        "RunAtLoad": True,
        # Relance seulement après une sortie anormale : un arrêt demandé reste un arrêt.
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": DELAI_RELANCE_S,
        "ExitTimeOut": DELAI_ARRET_S,
        "ProcessType": "Standard",
        "StandardOutPath": str(journaux / "estran.log"),
        "StandardErrorPath": str(journaux / "estran.log"),
    }
    return plistlib.dumps(donnees, fmt=plistlib.FMT_XML, sort_keys=True)


def _plan_macos_installation(
    commande: Sequence[str], env: Mapping[str, str], dossier: Path
) -> PlanDemarrage:
    domaine = f"gui/{_uid(env)}"
    plist = _fichier_plist(env)
    journaux = _accueil(env) / "Library" / "Logs" / "Estran"
    return PlanDemarrage(
        systeme="macos",
        mode="utilisateur",
        methode="LaunchAgent utilisateur",
        dossiers=(dossier, journaux),
        fichiers=(FichierService(plist, plist_launchagent(commande, dossier, journaux)),),
        commandes=(
            # Décharger une version précédente, sans erreur si elle n'existe pas.
            Commande(("launchctl", "bootout", f"{domaine}/{ETIQUETTE_MACOS}"), "décharger", True),
            Commande(("launchctl", "enable", f"{domaine}/{ETIQUETTE_MACOS}"), "autoriser"),
            Commande(("launchctl", "bootstrap", domaine, str(plist)), "charger et démarrer"),
        ),
        verifications=(Commande(("launchctl", "print", f"{domaine}/{ETIQUETTE_MACOS}"), "état"),),
        remarques=(f"journal : {journaux / 'estran.log'}",),
    )


def _plan_macos_retrait(env: Mapping[str, str]) -> PlanDemarrage:
    domaine = f"gui/{_uid(env)}"
    return PlanDemarrage(
        systeme="macos",
        mode="utilisateur",
        methode="LaunchAgent utilisateur",
        commandes=(
            Commande(("launchctl", "bootout", f"{domaine}/{ETIQUETTE_MACOS}"), "arrêter", True),
        ),
        a_supprimer=(_fichier_plist(env),),
        verifications=(Commande(("launchctl", "print", f"{domaine}/{ETIQUETTE_MACOS}"), "état"),),
    )


# --------------------------------------------------------------------------------------------
# Windows : tâche planifiée, repli sur la clé Run


def _compte_windows(env: Mapping[str, str]) -> str:
    utilisateur = env.get("USERNAME") or _utilisateur(env)
    domaine = env.get("USERDOMAIN")
    return f"{domaine}\\{utilisateur}" if domaine else utilisateur


def _ligne_de_commande(commande: Sequence[str]) -> str:
    return subprocess.list2cmdline(list(commande))


def tache_windows(commande: Sequence[str], dossier_travail: Path, compte: str) -> bytes:
    """Définition XML de la tâche planifiée, encodée en UTF-16 comme l'attend schtasks."""
    programme = escape(commande[0])
    arguments = escape(_ligne_de_commande(commande[1:]))
    compte = escape(compte)
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{DESCRIPTION}. Généré par « estran demarrage installer ».</Description>
    <URI>\\{NOM_TACHE_WINDOWS}</URI>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{compte}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Auteur">
      <UserId>{compte}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Auteur">
    <Exec>
      <Command>{programme}</Command>
      <Arguments>{arguments}</Arguments>
      <WorkingDirectory>{escape(str(dossier_travail))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
    # schtasks exige l'UTF-16 avec indicateur d'ordre des octets et des fins de ligne CRLF.
    return b"\xff\xfe" + xml.replace("\n", "\r\n").encode("utf-16-le")


_VERIFICATIONS_WINDOWS = (
    Commande(("schtasks", "/Query", "/TN", NOM_TACHE_WINDOWS), "tâche planifiée"),
    Commande(("reg", "query", CLE_RUN_WINDOWS, "/v", NOM_TACHE_WINDOWS), "clé Run"),
)


def _plan_windows_registre(commande: Sequence[str]) -> PlanDemarrage:
    return PlanDemarrage(
        systeme="windows",
        mode="utilisateur",
        methode="clé Run du registre utilisateur",
        commandes=(
            Commande(
                (
                    "reg",
                    "add",
                    CLE_RUN_WINDOWS,
                    "/v",
                    NOM_TACHE_WINDOWS,
                    "/t",
                    "REG_SZ",
                    "/d",
                    _ligne_de_commande(commande),
                    "/f",
                ),
                "lancer Estran à l'ouverture de session",
            ),
        ),
        verifications=(
            Commande(("reg", "query", CLE_RUN_WINDOWS, "/v", NOM_TACHE_WINDOWS), "état"),
        ),
        remarques=("la clé Run ne relance pas Estran après un crash : le superviseur s'en charge",),
    )


def _plan_windows_installation(
    commande: Sequence[str], env: Mapping[str, str], dossier: Path
) -> PlanDemarrage:
    xml = dossier / "demarrage" / "estran-tache.xml"
    return PlanDemarrage(
        systeme="windows",
        mode="utilisateur",
        methode="tâche planifiée à l'ouverture de session",
        dossiers=(dossier, xml.parent),
        fichiers=(FichierService(xml, tache_windows(commande, dossier, _compte_windows(env))),),
        commandes=(
            Commande(
                ("schtasks", "/Create", "/TN", NOM_TACHE_WINDOWS, "/XML", str(xml), "/F"),
                "créer la tâche planifiée",
            ),
            Commande(("schtasks", "/Run", "/TN", NOM_TACHE_WINDOWS), "démarrer maintenant", True),
        ),
        verifications=_VERIFICATIONS_WINDOWS,
        repli=_plan_windows_registre(commande),
    )


def _plan_windows_retrait(dossier: Path) -> PlanDemarrage:
    return PlanDemarrage(
        systeme="windows",
        mode="utilisateur",
        methode="tâche planifiée et clé Run",
        commandes=(
            Commande(("schtasks", "/End", "/TN", NOM_TACHE_WINDOWS), "arrêter", True),
            Commande(("schtasks", "/Delete", "/TN", NOM_TACHE_WINDOWS, "/F"), "supprimer", True),
            Commande(
                ("reg", "delete", CLE_RUN_WINDOWS, "/v", NOM_TACHE_WINDOWS, "/f"),
                "supprimer la clé Run",
                True,
            ),
        ),
        a_supprimer=(dossier / "demarrage" / "estran-tache.xml",),
        verifications=_VERIFICATIONS_WINDOWS,
    )


# --------------------------------------------------------------------------------------------
# Points d'entrée


def planifier_installation(
    systeme: str,
    commande: Sequence[str],
    *,
    env: Mapping[str, str],
    dossier_donnees: Path,
    mode: Mode = "utilisateur",
) -> PlanDemarrage:
    """Plan d'installation du démarrage automatique, sans effet de bord."""
    _verifier(systeme, mode, commande)
    if systeme == "windows":
        return _plan_windows_installation(commande, env, dossier_donnees)
    if systeme == "macos":
        return _plan_macos_installation(commande, env, dossier_donnees)
    return _plan_systemd_installation(systeme, commande, mode, env, dossier_donnees)


def planifier_retrait(
    systeme: str, *, env: Mapping[str, str], dossier_donnees: Path, mode: Mode = "utilisateur"
) -> PlanDemarrage:
    """Plan de retrait du démarrage automatique, sans effet de bord."""
    _verifier(systeme, mode, None)
    if systeme == "windows":
        return _plan_windows_retrait(dossier_donnees)
    if systeme == "macos":
        return _plan_macos_retrait(env)
    return _plan_systemd_retrait(systeme, mode, env)


def appliquer(plan: PlanDemarrage, executer: Executeur = executer_commande) -> list[str]:
    """Exécute un plan : dossiers, fichiers, commandes, suppressions. Renvoie un journal.

    Une commande obligatoire en échec lève ``ErreurPermanente``, sauf si le plan prévoit un
    repli : on l'applique alors à la place.
    """
    journal: list[str] = []
    try:
        for dossier in plan.dossiers:
            dossier.mkdir(parents=True, exist_ok=True)
        for fichier in plan.fichiers:
            fichier.chemin.parent.mkdir(parents=True, exist_ok=True)
            fichier.chemin.write_bytes(fichier.contenu)
            journal.append(f"écrit : {fichier.chemin}")
    except PermissionError as exc:
        raise ErreurPermanente(
            f"Écriture refusée ({exc.filename}). Le mode « systeme » demande les droits "
            "administrateur : relancer avec sudo."
        ) from exc

    for commande in plan.commandes:
        resultat = executer(commande.arguments)
        ligne = subprocess.list2cmdline(commande.arguments)
        if resultat.returncode == 0:
            journal.append(f"ok : {commande.description} ({ligne})")
            continue
        detail = (resultat.stderr or resultat.stdout or "").strip()
        if commande.optionnelle:
            journal.append(f"ignoré : {commande.description} ({ligne}) : {detail}")
            continue
        if plan.repli is not None:
            journal.append(f"échec : {commande.description} ({ligne}) : {detail}")
            journal.append(f"repli : {plan.repli.methode}")
            return journal + appliquer(plan.repli, executer)
        raise ErreurPermanente(
            f"Échec de « {commande.description} » ({ligne}), code {resultat.returncode} : {detail}"
        )

    for chemin in plan.a_supprimer:
        if chemin.exists():
            chemin.unlink()
            journal.append(f"supprimé : {chemin}")
    if plan.a_supprimer and plan.methode.startswith("service systemd"):
        resultat = executer(_commande_rechargement(plan.mode).arguments)
        journal.append("ok : relire les unités" if resultat.returncode == 0 else "ignoré : relire")
    return journal


def est_installe(plan: PlanDemarrage, executer: Executeur = executer_commande) -> bool:
    """Vrai si l'une des commandes de vérification du plan réussit."""
    return any(executer(c.arguments).returncode == 0 for c in plan.verifications)


def executable_windows_sans_console(executable: str) -> str:
    """Sous Windows, ``pythonw.exe`` évite d'ouvrir une console à l'ouverture de session."""
    chemin = PureWindowsPath(executable)
    if chemin.name.lower() == "python.exe":
        candidat = chemin.with_name("pythonw.exe")
        if Path(candidat).exists():
            return str(candidat)
    return executable
