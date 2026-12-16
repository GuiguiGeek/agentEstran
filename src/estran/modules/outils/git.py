"""Outils git : travailler sur un dépôt déclaré, jusqu'à la demande de fusion (ADR 0070).

Quatre outils, volontairement simples pour un petit modèle :

- ``git_preparer`` récupère le dépôt et ouvre une branche ``estran/…`` ;
- ``git_etat`` montre les fichiers modifiés et, au besoin, le détail d'un fichier ;
- ``git_enregistrer`` crée un commit de tout le travail en cours ;
- ``git_publier`` pousse la branche et ouvre la demande de fusion (pull request) sur GitHub.

Garde-fous :

- seuls les dépôts de ``outils.yaml`` (section ``depots``) sont joignables, en HTTPS ;
- l'arbre de travail est dans le dossier de travail du projet, donc visible du bac à sable
  (``/travail/depots/<nom>``) pour lancer les tests ; le dossier ``.git`` reste **hors** de
  ce dossier : du code exécuté dans le bac ne peut ni poser de crochet ni changer la
  configuration du dépôt, que git exécuterait ensuite hors du bac ;
- git tourne sans configuration système ni personnelle, sans crochets, sans sous-modules,
  sans liens symboliques, en HTTPS seulement ;
- on ne pousse qu'une branche ``estran/…``, sans jamais forcer : la branche de base n'est
  modifiée que par la fusion, faite par le propriétaire ;
- le jeton, limité à un dépôt, est lu dans le coffre au moment de l'appel et passé à git par
  l'environnement (jamais dans la ligne de commande ni dans l'adresse) ;
- un commit qui contient une clé reconnue (motifs du filtre de masquage) est refusé.

Sous-agents (ADR 0094) : dans le processus d'un sous-agent, chaque dépôt touché est ouvert
dans un ``git worktree`` éphémère (``depots/<nom>--<mission>``) sur une branche
``estran/sa-<mission>`` partant du dernier commit du parent ; ses métadonnées restent dans
le dossier ``.git`` du parent, hors du bac à sable. Le sous-agent ne publie jamais : à la fin
de l'épisode, l'arbre est supprimé et le résumé (branche, commits, fichiers) rendu au
parent, qui relit la branche avec ``git_etat`` puis l'intègre avec ``git_integrer`` (fusion
sur sa branche, tests dans le bac à sable, retour en arrière s'ils échouent).
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, ClassVar

import httpx

from estran.core.masquage import MOTIFS_CLES
from estran.core.outils import DepotGit, baliser, nom_sur
from estran.interfaces.erreurs import ErreurPermanente, ErreurTemporaire
from estran.interfaces.types import CategorieAction
from estran.modules.outils.base import MissionSousAgent, OutilBase, RessourcesOutils
from estran.modules.outils.execution import ExecuterCommande, formater_execution

__all__ = [
    "API_GITHUB",
    "PREFIXE_BRANCHE",
    "PREFIXE_SOUS_AGENT",
    "GitEnregistrer",
    "GitEtat",
    "GitIntegrer",
    "GitPreparer",
    "GitPublier",
    "cles_ajoutees",
    "cloturer_arbres_git",
    "nettoyer_arbres_mission",
]

C = CategorieAction
PREFIXE_BRANCHE = "estran/"
#: Branches éphémères des sous-agents, intégrées par le parent avec ``git_integrer``.
PREFIXE_SOUS_AGENT = PREFIXE_BRANCHE + "sa-"
API_GITHUB = "https://api.github.com"
DELAI_RESEAU_S = 300.0
DELAI_LOCAL_S = 60.0
SORTIE_MAX = 20_000
_SUFFIXE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


def cles_ajoutees(diff: str) -> list[str]:
    """Fichiers dont les lignes ajoutées contiennent une clé reconnue (ET-SEC-02)."""
    fichiers: list[str] = []
    courant = ""
    for ligne in diff.splitlines():
        if ligne.startswith("+++ "):
            courant = ligne[4:].removeprefix("b/")
        elif (
            ligne.startswith("+")
            and any(m.search(ligne) for m in MOTIFS_CLES)
            and courant not in fichiers
        ):
            fichiers.append(courant)
    return fichiers


def _tronquer(texte: str, maximum: int = SORTIE_MAX) -> str:
    if len(texte) <= maximum:
        return texte
    return texte[:maximum] + f"\n… ({len(texte) - maximum} caractères coupés)"


class _Git:
    """Lance git sur un dépôt dont le dossier ``.git`` est séparé de l'arbre de travail."""

    def __init__(
        self,
        depot: DepotGit,
        dossier_git: Path,
        arbre: Path,
        jeton: str | None,
        annexe: Path | None = None,
    ):
        self.depot = depot
        self.dossier_git = dossier_git
        self.arbre = arbre
        self.jeton = jeton
        #: Dossier des fichiers annexes (configuration vide, crochets vides), hors de l'arbre.
        self.annexe = annexe or dossier_git.parent

    def _config_vide(self) -> Path:
        """Fichier vide à la place de ~/.gitconfig (``os.devnull`` est mal lu sous Windows)."""
        vide = self.annexe / ".gitconfig-vide"
        if not vide.is_file():
            vide.parent.mkdir(parents=True, exist_ok=True)
            vide.write_text("", encoding="utf-8")
        return vide

    def _environnement(self) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(self.annexe),
            "LANG": "C",
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(self._config_vide()),
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": self.depot.auteur_nom,
            "GIT_AUTHOR_EMAIL": self.depot.auteur_email,
            "GIT_COMMITTER_NAME": self.depot.auteur_nom,
            "GIT_COMMITTER_EMAIL": self.depot.auteur_email,
        }
        if sys.platform == "win32":
            for nom in ("SYSTEMROOT", "TEMP", "TMP", "USERPROFILE"):
                if nom in os.environ:
                    env[nom] = os.environ[nom]
        if self.jeton:
            # En-tête d'authentification limité à l'adresse du dépôt, par l'environnement :
            # le jeton n'apparaît ni dans la liste des processus ni dans .git/config.
            paire = base64.b64encode(f"x-access-token:{self.jeton}".encode()).decode()
            env |= {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": f"http.{self.depot.url}.extraheader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {paire}",
            }
        return env

    def _commande(self, arguments: tuple[str, ...]) -> list[str]:
        sans_crochets = self.annexe / ".sans-crochets"
        sans_crochets.mkdir(parents=True, exist_ok=True)
        return [
            "git",
            f"--git-dir={self.dossier_git}",
            f"--work-tree={self.arbre}",
            "-c", f"core.hooksPath={sans_crochets}",
            "-c", "core.fsmonitor=false",
            "-c", "core.symlinks=false",
            "-c", "core.autocrlf=false",
            "-c", "credential.helper=",
            "-c", "protocol.allow=never",
            "-c", "protocol.https.allow=always",
            "-c", "submodule.recurse=false",
            "-c", "commit.gpgsign=false",
            "-c", "advice.detachedHead=false",
            *arguments,
        ]  # fmt: skip

    async def __call__(
        self, *arguments: str, delai: float = DELAI_LOCAL_S, verifier: bool = True
    ) -> tuple[int, str, str]:
        try:
            processus = await asyncio.create_subprocess_exec(
                *self._commande(arguments),
                cwd=str(self.arbre if self.arbre.is_dir() else self.annexe),
                env=self._environnement(),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise ErreurPermanente("git n'est pas installé sur cette machine.") from exc
        try:
            sortie, erreurs = await asyncio.wait_for(processus.communicate(), delai)
        except TimeoutError:
            processus.kill()
            await processus.wait()
            raise ErreurTemporaire(
                f"git {arguments[0]} : délai de {delai:.0f} s dépassé."
            ) from None
        code = processus.returncode or 0
        texte, err = sortie.decode(errors="replace"), erreurs.decode(errors="replace")
        if verifier and code != 0:
            raise ErreurPermanente(
                f"git {arguments[0]} a échoué (code {code}) : {_tronquer(err.strip(), 2000)}"
            )
        return code, texte, err


class _OutilGit(OutilBase):
    """Socle : choix du dépôt, emplacements et lancement de git."""

    PLATEFORMES = ("*",)
    #: Fabrique du client HTTP de l'API GitHub (remplacée dans les tests).
    client_http: ClassVar[Any] = None

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return shutil.which("git") is not None and bool(ressources.config().depots)

    def decrire(self) -> dict[str, Any]:
        fiche = super().decrire()
        noms = sorted(n for n, d in self.r.config().depots.items() if d.actif)
        if noms:
            fiche["description"] += f" Dépôts disponibles : {', '.join(noms)}."
        return fiche

    def _depot(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> tuple[str, DepotGit]:
        depots = self.r.config().depots
        nom = str(parametres.get("depot") or "")
        if not nom and len(depots) == 1:
            nom = next(iter(depots))
        depot = depots.get(nom)
        if depot is None:
            raise ErreurPermanente(
                f"Dépôt inconnu : « {nom} ». Dépôts déclarés : "
                + (", ".join(sorted(depots)) or "aucun")
                + "."
            )
        if not depot.permis(contexte.get("projet")):
            raise ErreurPermanente(f"Le dépôt « {nom} » n'est pas ouvert à ce projet.")
        return nom, depot

    def _jeton(self, depot: DepotGit, *, requis: bool) -> str | None:
        if not depot.secret:
            if requis:
                raise ErreurPermanente(
                    "Aucun jeton n'est configuré pour ce dépôt (« secret » dans outils.yaml) : "
                    "impossible de publier."
                )
            return None
        jeton = self.r.lire_secret(depot.secret) if self.r.lire_secret else None
        if not jeton and requis:
            raise ErreurPermanente(
                f"Secret « {depot.secret} » introuvable dans le coffre "
                f"(ou variable d'environnement {depot.secret.upper()})."
            )
        return jeton or None

    def _git(
        self, nom: str, depot: DepotGit, contexte: dict[str, Any], *, jeton: str | None = None
    ) -> _Git:
        """Dépôt de l'agent ; dans un sous-agent, son arbre éphémère (ADR 0094)."""
        mission = self.r.sous_agent
        if mission is not None:
            return _arbre_mission(self.r, mission, nom, depot)
        return _principal(self.r, contexte.get("projet"), nom, depot, jeton)

    @staticmethod
    async def _branche(git: _Git) -> str:
        _, sortie, _ = await git("symbolic-ref", "--short", "HEAD")
        return sortie.strip()

    @staticmethod
    def _pret(git: _Git) -> None:
        if not (git.dossier_git / "HEAD").is_file():
            raise ErreurPermanente("Dépôt pas encore préparé : appeler d'abord git_preparer.")


def _principal(
    r: RessourcesOutils, projet: str | None, nom: str, depot: DepotGit, jeton: str | None = None
) -> _Git:
    arbre = r.dossier_travail(projet) / "depots" / nom
    dossier_git = r.dossier_agent / "git" / nom_sur(projet or "general") / f"{nom}.git"
    return _Git(depot, dossier_git, arbre, jeton)


def _nom_arbre(nom: str, mission: str) -> str:
    return f"{nom}--{nom_sur(mission)}"


def _arbre_mission(
    r: RessourcesOutils, mission: MissionSousAgent, nom: str, depot: DepotGit
) -> _Git:
    """Worktree du sous-agent : son ``.git`` d'administration reste chez le parent."""
    principal = _principal(r, mission.projet, nom, depot)
    nom_arbre = _nom_arbre(nom, mission.id)
    return _Git(
        depot,
        principal.dossier_git / "worktrees" / nom_arbre,
        r.dossier_travail(mission.projet) / "depots" / nom_arbre,
        None,
        annexe=principal.annexe,
    )


async def _ouvrir_arbre_mission(
    r: RessourcesOutils, mission: MissionSousAgent, nom: str, depot: DepotGit
) -> tuple[_Git, str]:
    """Crée (ou reprend) l'arbre éphémère du sous-agent ; rend aussi la branche de départ."""
    principal = _principal(r, mission.projet, nom, depot)
    if not (principal.dossier_git / "HEAD").is_file():
        raise ErreurPermanente(
            f"Le dépôt « {nom} » n'est pas encore préparé : l'agent principal doit appeler "
            "git_preparer avant de confier la mission."
        )
    depart = (await principal("symbolic-ref", "--short", "HEAD"))[1].strip()
    arbre = _arbre_mission(r, mission, nom, depot)
    if nom in mission.arbres_git and (arbre.dossier_git / "HEAD").is_file():
        return arbre, depart
    commit = (await principal("rev-parse", "--verify", "HEAD"))[1].strip()
    branche = PREFIXE_SOUS_AGENT + nom_sur(mission.id)
    if arbre.arbre.exists() or arbre.dossier_git.exists():
        raise ErreurPermanente(f"Un arbre de la mission {mission.id} existe déjà pour « {nom} ».")
    arbre.arbre.parent.mkdir(parents=True, exist_ok=True)
    # --lock : un « git worktree prune » du parent ne l'efface pas pendant la mission.
    await principal(
        "worktree", "add", "-q", "--lock", "--no-checkout", "-b", branche,
        str(arbre.arbre), commit,
    )  # fmt: skip
    # Le fichier .git posé par git dans l'arbre est retiré : l'arbre est visible du bac à
    # sable, les métadonnées non (git est toujours lancé avec --git-dir).
    (arbre.arbre / ".git").unlink(missing_ok=True)
    mission.arbres_git[nom] = commit
    await arbre("reset", "-q", "--hard", commit)
    return arbre, depart


async def _resumer_arbre(arbre: _Git, depart: str) -> dict[str, Any]:
    branche = (await arbre("symbolic-ref", "--short", "HEAD", verifier=False))[1].strip()
    statut = (await arbre("status", "--porcelain", verifier=False))[1]
    commits = (await arbre("log", "--format=%h %s", f"{depart}..HEAD", verifier=False))[1]
    fichiers = (await arbre("diff", "--name-status", depart, "HEAD", verifier=False))[1]
    return {
        "branche": branche,
        "depart": depart[:12],
        "commits": [ligne for ligne in commits.splitlines() if ligne.strip()][:50],
        "fichiers": [ligne for ligne in fichiers.splitlines() if ligne.strip()][:200],
        "non_enregistre": bool(statut.strip()),
    }


async def cloturer_arbres_git(r: RessourcesOutils) -> list[dict[str, Any]]:
    """Fin d'épisode : résume chaque arbre éphémère, le supprime et rend le résumé.

    La branche n'est gardée que si elle porte des commits ; le travail non enregistré est
    perdu (le résumé le signale). Rien n'est poussé.
    """
    mission = r.sous_agent
    if mission is None:
        return []
    resumes: list[dict[str, Any]] = []
    depots = r.config().depots
    for nom, depart in list(mission.arbres_git.items()):
        depot = depots.get(nom)
        if depot is None:
            continue
        arbre = _arbre_mission(r, mission, nom, depot)
        principal = _principal(r, mission.projet, nom, depot)
        resume: dict[str, Any] = {"depot": nom}
        try:
            resume |= await _resumer_arbre(arbre, depart)
        except Exception as exc:  # le nettoyage passe avant le résumé
            resume["erreur"] = str(exc)
        await _supprimer_arbre(principal, arbre)
        if not resume.get("commits") and resume.get("branche"):
            await principal("branch", "-D", str(resume["branche"]), verifier=False)
            resume["branche"] = None
        mission.arbres_git.pop(nom, None)
        resumes.append(resume)
    return resumes


async def _supprimer_arbre(principal: _Git, arbre: _Git) -> None:
    shutil.rmtree(arbre.arbre, ignore_errors=True)
    shutil.rmtree(arbre.dossier_git, ignore_errors=True)
    await principal("worktree", "prune", verifier=False)


def nettoyer_arbres_mission(dossier_agent: Path, mission: str) -> int:
    """Filet de sécurité du parent (sous-agent arrêté de force) : efface les arbres
    éphémères de la mission et leurs métadonnées ; leurs branches restent. Rend leur nombre.
    """
    suffixe = "--" + nom_sur(mission)
    supprimes = 0
    for admin in (dossier_agent / "git").glob(f"*/*.git/worktrees/*{suffixe}"):
        shutil.rmtree(admin, ignore_errors=True)
        supprimes += 1
    for arbre in (dossier_agent / "travail").glob(f"*/depots/*{suffixe}"):
        shutil.rmtree(arbre, ignore_errors=True)
    return supprimes


class GitPreparer(_OutilGit):
    NOM = "git_preparer"
    DESCRIPTION = (
        "Récupère un dépôt git déclaré et ouvre une branche de travail estran/… partant de la "
        "branche de base (ou reprend la branche si elle existe déjà). Les fichiers sont "
        "ensuite dans depots/<nom> du dossier de travail (/travail/depots/<nom> dans le bac "
        "à sable) : les modifier avec les outils de fichiers, lancer les tests avec "
        "executer_commande, puis git_enregistrer et git_publier."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "depot": {"type": "string", "description": "Nom du dépôt déclaré."},
            "branche": {
                "type": "string",
                "description": "Fin du nom de branche (après estran/) ; défaut : la carte.",
            },
        },
    }
    CATEGORIES = (C.RESEAU, C.ECRITURE)

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        nom, depot = self._depot(parametres, contexte)
        if self.r.sous_agent is not None:
            return await self._preparer_mission(self.r.sous_agent, nom, depot)
        suffixe = str(parametres.get("branche") or "").removeprefix(PREFIXE_BRANCHE)
        if not suffixe:
            suffixe = nom_sur(str(contexte.get("carte") or "travail"))[:80]
        if not _SUFFIXE.match(suffixe) or ".." in suffixe or suffixe.endswith(".lock"):
            raise ErreurPermanente(f"Nom de branche invalide : « {suffixe} ».")
        branche = PREFIXE_BRANCHE + suffixe
        git = self._git(nom, depot, contexte, jeton=self._jeton(depot, requis=False))
        base = depot.branche_base
        git.arbre.mkdir(parents=True, exist_ok=True)
        if not (git.dossier_git / "HEAD").is_file():
            git.dossier_git.mkdir(parents=True, exist_ok=True)
            await git("init", "-q", f"--initial-branch={branche}")
            await git("remote", "add", "origin", depot.url)
        else:
            await git("remote", "set-url", "origin", depot.url)
        await git(
            "fetch", "-q", "--no-tags", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}",
            delai=DELAI_RESEAU_S,
        )  # fmt: skip
        code, _, _ = await git(
            "fetch", "-q", "--no-tags", "origin",
            f"+refs/heads/{branche}:refs/remotes/origin/{branche}",
            delai=DELAI_RESEAU_S, verifier=False,
        )  # fmt: skip
        distante = code == 0
        locale = (
            await git("rev-parse", "-q", "--verify", f"refs/heads/{branche}", verifier=False)
        )[0] == 0
        actuelle = (await git("symbolic-ref", "--short", "HEAD", verifier=False))[1].strip()
        if locale and actuelle == branche and await self._a_un_commit(git):
            etat = "reprise (travail local conservé)"
        else:
            _, modifs, _ = await git("status", "--porcelain", verifier=False)
            if modifs.strip() and await self._a_un_commit(git):
                raise ErreurPermanente(
                    f"Travail non enregistré sur {actuelle} : git_enregistrer avant de changer "
                    "de branche."
                )
            if locale:
                await git("checkout", "-q", "-f", branche)
                etat = "reprise de la branche locale"
            else:
                depart = f"origin/{branche}" if distante else f"origin/{base}"
                await git("checkout", "-q", "-f", "-B", branche, depart)
                etat = "reprise de la branche publiée" if distante else f"créée depuis {base}"
        _, journal, _ = await git("log", "-3", "--format=%h %s")
        return (
            f"Dépôt « {nom} » prêt sur la branche {branche} ({etat}).\n"
            f"Fichiers : depots/{nom} (dans le bac à sable : /travail/depots/{nom}).\n"
            + baliser("journal_git", journal.strip() or "(aucun commit)", depot=nom)
        )

    async def _preparer_mission(self, mission: MissionSousAgent, nom: str, depot: DepotGit) -> str:
        arbre, depart = await _ouvrir_arbre_mission(self.r, mission, nom, depot)
        branche = await self._branche(arbre)
        dossier = arbre.arbre.name
        return (
            f"Dépôt « {nom} » prêt dans un arbre à toi seul, branche {branche} (depuis le "
            f"dernier commit de {depart}).\n"
            f"Fichiers : depots/{dossier} (dans le bac à sable : /travail/depots/{dossier}).\n"
            "Enregistre ton travail avec git_enregistrer : à la fin de la mission, l'arbre est "
            "supprimé et seuls les commits sont rendus à l'agent principal (pas de publication)."
        )

    @staticmethod
    async def _a_un_commit(git: _Git) -> bool:
        return (await git("rev-parse", "-q", "--verify", "HEAD", verifier=False))[0] == 0


class GitEtat(_OutilGit):
    NOM = "git_etat"
    DESCRIPTION = (
        "Montre la branche, les fichiers modifiés depuis le dernier commit et les commits pas "
        "encore publiés ; avec « fichier », le détail des changements de ce fichier."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "depot": {"type": "string"},
            "fichier": {"type": "string", "description": "Chemin dans le dépôt (facultatif)."},
            "branche": {
                "type": "string",
                "description": (
                    "Branche estran/sa-… rendue par un sous-agent : montre ses commits et "
                    "son diff par rapport à ta branche, avant git_integrer."
                ),
            },
        },
    }
    CATEGORIES = (C.LECTURE,)

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        nom, depot = self._depot(parametres, contexte)
        git = self._git(nom, depot, contexte)
        if self.r.sous_agent is not None and not (git.dossier_git / "HEAD").is_file():
            git, _ = await _ouvrir_arbre_mission(self.r, self.r.sous_agent, nom, depot)
        self._pret(git)
        branche_sa = self.texte(parametres, "branche", requis=False).strip()
        if branche_sa:
            return await self._relire(git, nom, branche_sa)
        fichier = self.texte(parametres, "fichier", requis=False)
        if fichier:
            if fichier.startswith(("-", "/")) or ".." in Path(fichier).parts:
                raise ErreurPermanente(f"Chemin invalide : « {fichier} ».")
            suivi = (await git("ls-files", "--error-unmatch", "--", fichier, verifier=False))[0]
            if suivi != 0:
                cible = (git.arbre / fichier).resolve()
                if not cible.is_relative_to(git.arbre.resolve()) or not cible.is_file():
                    return baliser("diff_git", "(aucun changement)", fichier=fichier)
                contenu = cible.read_text(encoding="utf-8", errors="replace")
                lignes = "\n".join(f"+{ligne}" for ligne in contenu.splitlines())
                diff = f"--- /dev/null\n+++ b/{fichier}\n{lignes}"
            else:
                _, diff, _ = await git("diff", "HEAD", "--", fichier)
            return baliser("diff_git", _tronquer(diff) or "(aucun changement)", fichier=fichier)
        branche = await self._branche(git)
        _, statut, _ = await git("status", "--porcelain=v1", "--untracked-files=all")
        base = f"origin/{depot.branche_base}"
        _, a_publier, _ = await git("log", "--format=%h %s", f"{base}..HEAD", verifier=False)
        return (
            f"Branche {branche} du dépôt « {nom} ».\n"
            + baliser("fichiers_modifies", _tronquer(statut.rstrip()) or "(aucun)", depot=nom)
            + "\n"
            + baliser("commits_depuis_la_base", a_publier.strip() or "(aucun)", depot=nom)
        )

    async def _relire(self, git: _Git, nom: str, branche: str) -> str:
        if self.r.sous_agent is not None:
            raise ErreurPermanente("Un sous-agent ne relit pas les branches des autres.")
        commit = await _commit_sous_agent(git, branche)
        _, commits, _ = await git("log", "--format=%h %s", f"HEAD..{commit}")
        _, stat, _ = await git("diff", "--stat", f"HEAD...{commit}")
        _, diff, _ = await git("diff", "--no-color", f"HEAD...{commit}")
        self.r.relus_git.add(f"{nom}:{commit}")
        return (
            f"Branche {branche} du dépôt « {nom} », à intégrer sur "
            f"{await self._branche(git)}.\n"
            + baliser("commits_a_integrer", commits.strip() or "(aucun)", depot=nom)
            + "\n"
            + baliser("resume_diff", _tronquer(stat.rstrip(), 4000) or "(aucun)", depot=nom)
            + "\n"
            + baliser("diff_git", _tronquer(diff) or "(aucun changement)", depot=nom)
            + "\nSi ce travail convient : git_integrer avec cette branche (et la commande de "
            "tests)."
        )


async def _commit_sous_agent(git: _Git, branche: str) -> str:
    if not branche.startswith(PREFIXE_SOUS_AGENT) or not _SUFFIXE.match(
        branche.removeprefix(PREFIXE_BRANCHE)
    ):
        raise ErreurPermanente(
            f"Branche « {branche} » : seules les branches {PREFIXE_SOUS_AGENT}… des "
            "sous-agents se relisent et s'intègrent."
        )
    code, sortie, _ = await git(
        "rev-parse", "-q", "--verify", f"refs/heads/{branche}^{{commit}}", verifier=False
    )
    if code != 0:
        raise ErreurPermanente(f"Branche {branche} introuvable (déjà intégrée ?).")
    return sortie.strip()


class GitEnregistrer(_OutilGit):
    NOM = "git_enregistrer"
    DESCRIPTION = (
        "Enregistre tout le travail en cours du dépôt dans un commit, avec le message donné "
        "(une ligne claire, puis le détail si besoin). Refusé si une clé secrète y figure."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "depot": {"type": "string"},
            "message": {"type": "string", "description": "Message du commit."},
        },
        "required": ["message"],
    }
    CATEGORIES = (C.ECRITURE,)

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        nom, depot = self._depot(parametres, contexte)
        message = self.texte(parametres, "message").strip()
        if len(message) > 5000:
            raise ErreurPermanente("Message de commit trop long (5000 caractères au plus).")
        git = self._git(nom, depot, contexte)
        self._pret(git)
        branche = await self._branche(git)
        if not branche.startswith(PREFIXE_BRANCHE):
            raise ErreurPermanente(
                f"Branche {branche} : seules les branches estran/… sont permises."
            )
        await git("add", "-A")
        _, diff, _ = await git("diff", "--cached", "-U0", "--no-color")
        if not diff.strip():
            return "Rien à enregistrer : aucun changement depuis le dernier commit."
        suspects = cles_ajoutees(diff)
        if suspects:
            await git("reset", "-q")
            raise ErreurPermanente(
                "Commit refusé : une clé secrète semble présente dans "
                + ", ".join(suspects)
                + ". La retirer (la lire depuis le coffre ou une variable d'environnement)."
            )
        await git("commit", "-q", "--no-verify", "-m", message)
        _, resume, _ = await git("show", "--stat", "--format=%h %s", "HEAD")
        return f"Commit créé sur {branche}.\n" + baliser("commit_git", _tronquer(resume.strip()))


class GitPublier(_OutilGit):
    NOM = "git_publier"
    DESCRIPTION = (
        "Publie la branche estran/… sur le dépôt distant (sans jamais forcer) puis ouvre la "
        "demande de fusion vers la branche de base, ou donne celle qui existe déjà. Le "
        "propriétaire relit et fusionne lui-même."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "depot": {"type": "string"},
            "titre": {"type": "string", "description": "Titre de la demande de fusion."},
            "description": {
                "type": "string",
                "description": "Ce qui a changé, pourquoi, et comment cela a été vérifié.",
            },
        },
        "required": ["titre"],
    }
    CATEGORIES = (C.ENVOI_EXTERNE, C.PUBLICATION)
    CONSEQUENCES = "Pousse une branche sur le dépôt distant et y ouvre une demande de fusion."

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return super().disponible(ressources) and ressources.lire_secret is not None

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        if self.r.sous_agent is not None:
            raise ErreurPermanente(
                "Un sous-agent ne publie pas : ses commits sont rendus à l'agent principal."
            )
        nom, depot = self._depot(parametres, contexte)
        titre = self.texte(parametres, "titre").strip()[:250]
        description = self.texte(parametres, "description", requis=False)
        jeton = self._jeton(depot, requis=True)
        assert jeton is not None
        git = self._git(nom, depot, contexte, jeton=jeton)
        self._pret(git)
        branche = await self._branche(git)
        if not branche.startswith(PREFIXE_BRANCHE) or branche == depot.branche_base:
            raise ErreurPermanente(f"Branche {branche} : seules les branches estran/… se publient.")
        _, modifs, _ = await git("status", "--porcelain")
        if modifs.strip():
            raise ErreurPermanente("Travail non enregistré : appeler git_enregistrer d'abord.")
        code, _, erreurs = await git(
            "push", "--porcelain", "origin", f"refs/heads/{branche}:refs/heads/{branche}",
            delai=DELAI_RESEAU_S, verifier=False,
        )  # fmt: skip
        if code != 0:
            if "rejected" in erreurs or "non-fast-forward" in erreurs or "fetch first" in erreurs:
                raise ErreurPermanente(
                    f"La branche {branche} a changé sur le dépôt distant : relancer "
                    "git_preparer pour la reprendre, puis republier."
                )
            raise ErreurPermanente(
                f"Envoi refusé (code {code}) : {_tronquer(erreurs.strip(), 2000)}"
            )
        github = depot.github()
        if github is None:
            return (
                f"Branche {branche} publiée sur {depot.url}. Ouvrir la demande de fusion à la main."
            )
        carte = contexte.get("carte")
        corps = (description.strip() + "\n\n" if description.strip() else "") + (
            f"---\n_Préparée par Estran (agent {contexte.get('agent') or self.r.agent}"
            + (f", carte {carte}" if carte else "")
            + ")._"
        )
        url = await self._demande_fusion(github, jeton, branche, depot, titre, corps)
        return f"Branche {branche} publiée. Demande de fusion : {url}"

    def _client(self) -> httpx.AsyncClient:
        fabrique = type(self).client_http
        if fabrique is not None:
            client: httpx.AsyncClient = fabrique()
            return client
        return httpx.AsyncClient(timeout=30, follow_redirects=False)

    async def _demande_fusion(
        self,
        github: tuple[str, str],
        jeton: str,
        branche: str,
        depot: DepotGit,
        titre: str,
        corps: str,
    ) -> str:
        proprietaire, nom_depot = github
        entetes = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {jeton}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Estran",
        }
        adresse = f"{API_GITHUB}/repos/{proprietaire}/{nom_depot}/pulls"
        async with self._client() as client:
            try:
                existantes = await client.get(
                    adresse,
                    params={"head": f"{proprietaire}:{branche}", "state": "open"},
                    headers=entetes,
                )
                if existantes.status_code == 200 and existantes.json():
                    return str(existantes.json()[0]["html_url"])
                reponse = await client.post(
                    adresse,
                    json={
                        "title": titre,
                        "head": branche,
                        "base": depot.branche_base,
                        "body": corps,
                        "draft": depot.brouillon,
                        "maintainer_can_modify": True,
                    },
                    headers=entetes,
                )
            except httpx.HTTPError as exc:
                raise ErreurTemporaire(f"API GitHub injoignable : {exc}") from exc
        if reponse.status_code == 201:
            return str(reponse.json()["html_url"])
        if reponse.status_code in (401, 403):
            raise ErreurPermanente(
                "GitHub refuse le jeton : vérifier qu'il donne « Pull requests » en écriture "
                "sur ce dépôt."
            )
        raise ErreurPermanente(
            f"Demande de fusion refusée par GitHub ({reponse.status_code}) : "
            + _tronquer(reponse.text, 1000)
        )


class GitIntegrer(_OutilGit):
    NOM = "git_integrer"
    DESCRIPTION = (
        "Intègre sur ta branche estran/… la branche estran/sa-… rendue par un sous-agent, "
        "après l'avoir relue avec git_etat (paramètre branche). Avec « tests », la commande "
        "est lancée dans le bac à sable depuis le dossier du dépôt une fois la fusion faite : "
        "si elle échoue, la fusion est annulée."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "depot": {"type": "string"},
            "branche": {"type": "string", "description": "Branche estran/sa-… à intégrer."},
            "tests": {
                "type": "string",
                "description": "Commande de tests (ex. « uv run pytest -q ») ; recommandée.",
            },
        },
        "required": ["branche"],
    }
    CATEGORIES = (C.ECRITURE, C.EXECUTION)

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        if self.r.sous_agent is not None:
            raise ErreurPermanente("Un sous-agent n'intègre pas de branche.")
        nom, depot = self._depot(parametres, contexte)
        branche_sa = self.texte(parametres, "branche").strip()
        tests = self.texte(parametres, "tests", requis=False).strip()
        if tests and self.r.bac is None:
            raise ErreurPermanente("Pas de bac à sable : impossible de lancer les tests.")
        git = self._git(nom, depot, contexte)
        self._pret(git)
        branche = await self._branche(git)
        if not branche.startswith(PREFIXE_BRANCHE) or branche.startswith(PREFIXE_SOUS_AGENT):
            raise ErreurPermanente(
                f"Branche courante {branche} : l'intégration se fait sur ta branche estran/…."
            )
        commit = await _commit_sous_agent(git, branche_sa)
        if f"{nom}:{commit}" not in self.r.relus_git:
            raise ErreurPermanente(
                f"Relire d'abord la branche : git_etat avec branche={branche_sa}."
            )
        _, modifs, _ = await git("status", "--porcelain")
        if modifs.strip():
            raise ErreurPermanente("Travail non enregistré : appeler git_enregistrer d'abord.")
        avant = (await git("rev-parse", "--verify", "HEAD"))[1].strip()
        code, sortie, erreurs = await git(
            "merge", "--no-ff", "--no-edit", "-m", f"Intègre {branche_sa} (sous-agent)", commit,
            verifier=False,
        )  # fmt: skip
        if code != 0:
            _, conflits, _ = await git("diff", "--name-only", "--diff-filter=U", verifier=False)
            await git("merge", "--abort", verifier=False)
            await git("reset", "-q", "--hard", avant, verifier=False)
            raise ErreurPermanente(
                "Fusion impossible, rien n'a changé : "
                + (
                    "conflits dans " + ", ".join(conflits.split())
                    if conflits.strip()
                    else _tronquer((erreurs or sortie).strip(), 2000)
                )
                + ". Reprendre ces changements à la main ou relancer un sous-agent."
            )
        rapport = ""
        if tests:
            resultat = await self._tests(contexte, git.arbre, tests)
            rapport = formater_execution(resultat, tests)
            if resultat.get("code") != 0 or resultat.get("delai_depasse"):
                await git("reset", "-q", "--hard", avant)
                return (
                    f"Tests en échec : fusion de {branche_sa} annulée, {branche} inchangée "
                    "(la branche du sous-agent reste disponible).\n" + rapport
                )
        await git("branch", "-D", branche_sa, verifier=False)
        self.r.relus_git.discard(f"{nom}:{commit}")
        _, resume, _ = await git("show", "--stat", "--format=%h %s", "HEAD")
        return (
            f"{branche_sa} intégrée sur {branche}"
            + (" (tests réussis)" if tests else " (sans tests)")
            + ".\n"
            + baliser("commit_git", _tronquer(resume.strip(), 4000))
            + ("\n" + rapport if rapport else "")
        )

    def decrire(self) -> dict[str, Any]:
        fiche = super().decrire()
        if self.r.bac is not None and not self.r.bac.isolation_forte:
            # Comme executer_commande : sans isolation, les tests passent par le propriétaire.
            fiche["approbation_requise"] = True
            fiche["consequences"] = (
                "Mode restreint : la commande de tests n'est pas isolée du système."
            )
        return fiche

    async def _tests(self, contexte: dict[str, Any], arbre: Path, tests: str) -> dict[str, Any]:
        execution = ExecuterCommande(self.r)
        # Le bac restreint part d'un dossier jetable : y aller par le chemin de l'arbre ;
        # ailleurs, chemin relatif au dossier de travail vu par le bac.
        restreint = execution.bac.mecanisme == "restreint"
        dossier = str(arbre) if restreint else f"depots/{arbre.name}"
        if execution.bac.mecanisme == "restreint" and sys.platform == "win32":
            commande = ["cmd", "/d", "/s", "/c", f'cd /d "{dossier}" && {tests}']
        else:
            commande = ["sh", "-c", f"cd '{dossier}' && {tests}"]
        return await execution._lancer(contexte, commande)
