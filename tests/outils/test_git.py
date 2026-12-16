"""ADR 0070 : outils git (préparer, état, enregistrer, publier) sur un dépôt déclaré."""

import asyncio
import dataclasses
import json
import shutil
import subprocess
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from estran.core.outils import ConfigOutils, DepotGit
from estran.interfaces.erreurs import ErreurPermanente
from estran.modules.bac_a_sable import BacRestreint
from estran.modules.outils import (
    GitEnregistrer,
    GitEtat,
    GitIntegrer,
    GitPreparer,
    GitPublier,
    MissionSousAgent,
    RessourcesOutils,
    construire_catalogue,
)
from estran.modules.outils import git as module_git
from estran.modules.outils.git import cloturer_arbres_git, nettoyer_arbres_mission

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git absent")

URL = "https://github.com/moi/projet"
CTX = {"agent": "principal", "projet": "web", "carte": "C1"}
JETON = "jeton-de-test"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _git(*arguments: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip


@pytest.fixture
def distant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dépôt « distant » nu avec un commit sur main, joint à la place de github.com."""
    nu = tmp_path / "distant.git"
    _git("init", "-q", "--bare", "--initial-branch=main", str(nu), cwd=tmp_path)
    graine = tmp_path / "graine"
    _git("init", "-q", "--initial-branch=main", str(graine), cwd=tmp_path)
    (graine / "README.md").write_text("# Projet\n", encoding="utf-8")
    _git("add", "-A", cwd=graine)
    _git("commit", "-q", "-m", "Départ", cwd=graine)
    _git("push", "-q", str(nu), "main", cwd=graine)

    origine = module_git._Git._commande

    def commande(self: Any, arguments: tuple[str, ...]) -> list[str]:
        ligne = origine(self, arguments)
        return [
            ligne[0], "-c", f"url.file://{nu}.insteadOf={URL}",
            "-c", "protocol.file.allow=always", *ligne[1:],
        ]  # fmt: skip

    monkeypatch.setattr(module_git._Git, "_commande", commande)
    return nu


@pytest.fixture
def ressources(tmp_path: Path) -> RessourcesOutils:
    config = ConfigOutils(depots={"projet": DepotGit(url=URL, secret="jeton_projet")})
    return RessourcesOutils(
        agent="principal",
        dossier_agent=tmp_path / "agent",
        config=lambda: config,
        systeme="linux",
        bac=BacRestreint(tmp_path / "bacs"),
        lire_secret=lambda nom: JETON if nom == "jeton_projet" else None,
    )


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    requetes: list[httpx.Request] = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        requetes.append(requete)
        if requete.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(201, json={"html_url": "https://github.com/moi/projet/pull/7"})

    monkeypatch.setattr(
        GitPublier,
        "client_http",
        staticmethod(lambda: httpx.AsyncClient(transport=httpx.MockTransport(repondre))),
    )
    return requetes


def test_du_clone_a_la_demande_de_fusion(
    ressources: RessourcesOutils, distant: Path, github: list[httpx.Request]
) -> None:
    pret = run(GitPreparer(ressources).executer({}, CTX))
    assert "branche estran/C1 (créée depuis main)" in pret
    arbre = ressources.dossier_travail("web") / "depots" / "projet"
    assert (arbre / "README.md").read_text() == "# Projet\n"
    # Le dossier .git est hors du dossier de travail, donc hors du bac à sable.
    assert not (arbre / ".git").exists()

    (arbre / "nouveau.py").write_text("print('bonjour')\n", encoding="utf-8")
    etat = run(GitEtat(ressources).executer({}, CTX))
    assert "?? nouveau.py" in etat and "estran/C1" in etat
    assert "+print('bonjour')" in run(GitEtat(ressources).executer({"fichier": "nouveau.py"}, CTX))

    fait = run(GitEnregistrer(ressources).executer({"message": "Ajoute nouveau.py"}, CTX))
    assert "Commit créé sur estran/C1" in fait
    assert "Rien à enregistrer" in run(GitEnregistrer(ressources).executer({"message": "x"}, CTX))

    publie = run(GitPublier(ressources).executer({"titre": "Nouveau", "description": "Test"}, CTX))
    assert publie.endswith("https://github.com/moi/projet/pull/7")
    assert "estran/C1" in _git("branch", "--list", cwd=distant)
    assert _git("log", "-1", "--format=%s", "main", cwd=distant).strip() == "Départ"
    assert _git("log", "-1", "--format=%an", "estran/C1", cwd=distant).strip() == "Estran"

    creation = json.loads(github[-1].content)
    assert creation["head"] == "estran/C1" and creation["base"] == "main"
    assert "carte C1" in creation["body"]
    assert github[-1].headers["Authorization"] == f"Bearer {JETON}"
    assert str(github[-1].url) == "https://api.github.com/repos/moi/projet/pulls"


def test_reprise_garde_le_travail_local(ressources: RessourcesOutils, distant: Path) -> None:
    run(GitPreparer(ressources).executer({}, CTX))
    arbre = ressources.dossier_travail("web") / "depots" / "projet"
    (arbre / "a.txt").write_text("a", encoding="utf-8")
    run(GitEnregistrer(ressources).executer({"message": "a"}, CTX))
    assert "reprise (travail local conservé)" in run(GitPreparer(ressources).executer({}, CTX))
    assert (arbre / "a.txt").is_file()

    (arbre / "b.txt").write_text("b", encoding="utf-8")
    with pytest.raises(ErreurPermanente, match="git_enregistrer avant"):
        run(GitPreparer(ressources).executer({"branche": "autre"}, CTX))


def test_cle_secrete_refusee(ressources: RessourcesOutils, distant: Path) -> None:
    run(GitPreparer(ressources).executer({}, CTX))
    arbre = ressources.dossier_travail("web") / "depots" / "projet"
    (arbre / "config.py").write_text('JETON = "ghp_' + "a" * 36 + '"\n', encoding="utf-8")
    with pytest.raises(ErreurPermanente, match=r"config\.py"):
        run(GitEnregistrer(ressources).executer({"message": "oups"}, CTX))
    assert "config.py" in run(GitEtat(ressources).executer({}, CTX))


def test_crochet_pose_dans_l_arbre_ignore(ressources: RessourcesOutils, distant: Path) -> None:
    """Du code lancé dans le bac ne peut pas faire exécuter un crochet hors du bac."""
    run(GitPreparer(ressources).executer({}, CTX))
    arbre = ressources.dossier_travail("web") / "depots" / "projet"
    temoin = arbre.parent / "temoin"
    crochets = arbre / ".git" / "hooks"
    crochets.mkdir(parents=True)
    crochet = crochets / "pre-commit"
    crochet.write_text(f"#!/bin/sh\ntouch {temoin}\n", encoding="utf-8")
    crochet.chmod(0o755)
    (arbre / ".git" / "config").write_text(f"[core]\n\thooksPath = {crochets}\n")
    (arbre / "c.txt").write_text("c", encoding="utf-8")
    run(GitEnregistrer(ressources).executer({"message": "c"}, CTX))
    assert not temoin.exists()


def test_garde_fous(ressources: RessourcesOutils, distant: Path) -> None:
    with pytest.raises(ErreurPermanente, match="git_preparer"):
        run(GitEtat(ressources).executer({}, CTX))
    with pytest.raises(ErreurPermanente, match="Dépôt inconnu"):
        run(GitPreparer(ressources).executer({"depot": "autre"}, CTX))
    with pytest.raises(ErreurPermanente, match="Nom de branche invalide"):
        run(GitPreparer(ressources).executer({"branche": "../main"}, CTX))
    sans_jeton = RessourcesOutils(
        agent="principal", dossier_agent=ressources.dossier_agent, config=ressources.config,
        systeme="linux", lire_secret=lambda _n: None,
    )  # fmt: skip
    run(GitPreparer(sans_jeton).executer({}, CTX))
    with pytest.raises(ErreurPermanente, match="introuvable"):
        run(GitPublier(sans_jeton).executer({"titre": "x"}, CTX))


def test_projet_non_autorise(tmp_path: Path) -> None:
    config = ConfigOutils(depots={"projet": DepotGit(url=URL, projets=["web"])})
    r = RessourcesOutils(agent="a", dossier_agent=tmp_path, config=lambda: config, systeme="linux")
    with pytest.raises(ErreurPermanente, match="pas ouvert à ce projet"):
        run(GitPreparer(r).executer({}, {**CTX, "projet": "autre"}))


def test_configuration_des_depots() -> None:
    assert DepotGit(url="https://github.com/moi/projet.git/").github() == ("moi", "projet")
    assert DepotGit(url="https://gitlab.com/moi/projet").github() is None
    for mauvaise in (
        "http://github.com/moi/projet",
        "https://jeton@github.com/moi/projet",
        "https://github.com/moi/projet?x=1",
        "git@github.com:moi/projet.git",
    ):
        with pytest.raises(ValidationError):
            DepotGit(url=mauvaise)
    with pytest.raises(ValidationError):
        DepotGit(url=URL, branche_base="estran/x")


def test_catalogue(ressources: RessourcesOutils, tmp_path: Path) -> None:
    noms = {o.decrire()["nom"] for o in construire_catalogue(ressources).outils()}
    assert {"git_preparer", "git_etat", "git_enregistrer", "git_publier"} <= noms
    fiche = GitPublier(ressources).decrire()
    assert set(fiche["categories"]) == {"envoi_externe", "publication"}
    assert "Dépôts disponibles : projet." in fiche["description"]
    sans_depot = RessourcesOutils(
        agent="a", dossier_agent=tmp_path, config=ConfigOutils, systeme="linux"
    )
    noms = {o.decrire()["nom"] for o in construire_catalogue(sans_depot).outils()}
    assert not any(n.startswith("git_") for n in noms)


def test_git_etat_sans_mutation_index_et_mise_a_jour_origin(
    distant: Path, ressources: RessourcesOutils, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = {"carte": "C85", "projet": "p"}
    run(GitPreparer(ressources).executer({"depot": "projet"}, ctx))
    arbre = GitPreparer(ressources)._git("projet", ressources.config().depots["projet"], ctx).arbre
    (arbre / "nouveau.txt").write_text("ligne 1\nligne 2\n", encoding="utf-8")

    # git_etat sur fichier non suivi ne doit pas modifier l'index (pas de git add -N).
    diff = run(GitEtat(ressources).executer({"depot": "projet", "fichier": "nouveau.txt"}, ctx))
    assert "+ligne 1" in diff
    etat = run(GitEtat(ressources).executer({"depot": "projet"}, ctx))
    assert "?? nouveau.txt" in etat

    # Changer l'URL du dépôt dans la config et relancer GitPreparer met à jour origin.
    nouvelle_url = "https://github.com/moi/projet-v2"
    origine = module_git._Git._commande

    def commande_v2(self: Any, arguments: tuple[str, ...]) -> list[str]:
        ligne = origine(self, arguments)
        return [
            ligne[0], "-c", f"url.file://{distant}.insteadOf={nouvelle_url}", *ligne[1:]
        ]  # fmt: skip

    monkeypatch.setattr(module_git._Git, "_commande", commande_v2)
    ancien_cfg = ressources.config()
    depot_v2 = ancien_cfg.depots["projet"].model_copy(update={"url": nouvelle_url})
    cfg2 = ancien_cfg.model_copy(update={"depots": {"projet": depot_v2}})
    res2 = RessourcesOutils(
        agent=ressources.agent,
        dossier_agent=ressources.dossier_agent,
        config=lambda: cfg2,
        systeme=ressources.systeme,
        lire_secret=ressources.lire_secret,
    )
    (arbre / "nouveau.txt").unlink()
    run(GitPreparer(res2).executer({"depot": "projet"}, ctx))
    git = GitPreparer(res2)._git("projet", depot_v2, ctx)
    _, url_lue, _ = run(git("config", "--get", "remote.origin.url"))
    assert url_lue.strip() == nouvelle_url


# --- Sous-agents : arbres éphémères et intégration contrôlée (ADR 0094) ---------------------


def _mission(ressources: RessourcesOutils, id_mission: str) -> RessourcesOutils:
    return dataclasses.replace(
        ressources, sous_agent=MissionSousAgent(id_mission, "web"), relus_git=set()
    )


async def _travailler(sa: RessourcesOutils, fichier: str, contenu: str) -> str:
    pret = await GitPreparer(sa).executer({}, CTX)
    assert sa.sous_agent is not None
    arbre = sa.dossier_travail("web") / "depots" / f"projet--{sa.sous_agent.id}"
    (arbre / fichier).write_text(contenu, encoding="utf-8")
    await GitEnregistrer(sa).executer({"message": f"Écrit {fichier}"}, CTX)
    return pret


def test_deux_sous_agents_en_parallele_puis_integration(
    ressources: RessourcesOutils, distant: Path
) -> None:
    run(GitPreparer(ressources).executer({}, CTX))
    principal = ressources.dossier_travail("web") / "depots" / "projet"
    dossier_git = ressources.dossier_agent / "git" / "web" / "projet.git"
    sa1, sa2 = _mission(ressources, "m1"), _mission(ressources, "m2")

    async def ensemble() -> list[str]:
        return list(
            await asyncio.gather(_travailler(sa1, "a.txt", "a\n"), _travailler(sa2, "b.txt", "b\n"))
        )

    prets = run(ensemble())
    assert "branche estran/sa-m1" in prets[0] and "depots/projet--m1" in prets[0]
    for nom in ("m1", "m2"):
        arbre = ressources.dossier_travail("web") / "depots" / f"projet--{nom}"
        assert (arbre / "README.md").is_file()
        # Métadonnées hors de l'arbre, donc hors du bac à sable.
        assert not (arbre / ".git").exists()
        assert (dossier_git / "worktrees" / f"projet--{nom}" / "HEAD").is_file()
    assert not (principal / "a.txt").exists() and not (principal / "b.txt").exists()
    # Un sous-agent ne publie jamais.
    with pytest.raises(ErreurPermanente, match="ne publie pas"):
        run(GitPublier(sa1).executer({"titre": "x"}, CTX))

    resume1, resume2 = run(cloturer_arbres_git(sa1)), run(cloturer_arbres_git(sa2))
    assert resume1[0]["branche"] == "estran/sa-m1" and resume1[0]["fichiers"] == ["A\ta.txt"]
    assert len(resume1[0]["commits"]) == 1 and not resume1[0]["non_enregistre"]
    assert resume2[0]["branche"] == "estran/sa-m2"
    for nom in ("m1", "m2"):
        assert not (ressources.dossier_travail("web") / "depots" / f"projet--{nom}").exists()
    assert not (dossier_git / "worktrees").exists() or not any(
        (dossier_git / "worktrees").iterdir()
    )

    integrer = GitIntegrer(ressources)
    with pytest.raises(ErreurPermanente, match="Relire d'abord"):
        run(integrer.executer({"branche": "estran/sa-m1"}, CTX))
    relu = run(GitEtat(ressources).executer({"branche": "estran/sa-m1"}, CTX))
    assert "Écrit a.txt" in relu and "+a" in relu
    fait = run(integrer.executer({"branche": "estran/sa-m1", "tests": "test -f a.txt"}, CTX))
    assert "intégrée sur estran/C1 (tests réussis)" in fait
    assert (principal / "a.txt").is_file()
    with pytest.raises(ErreurPermanente, match="introuvable"):
        run(GitEtat(ressources).executer({"branche": "estran/sa-m1"}, CTX))

    run(GitEtat(ressources).executer({"branche": "estran/sa-m2"}, CTX))
    avant = (principal / "a.txt").read_text()
    echec = run(integrer.executer({"branche": "estran/sa-m2", "tests": "false"}, CTX))
    assert "Tests en échec" in echec and not (principal / "b.txt").exists()
    assert (principal / "a.txt").read_text() == avant
    fait = run(integrer.executer({"branche": "estran/sa-m2"}, CTX))
    assert "(sans tests)" in fait and (principal / "b.txt").is_file()


def test_integration_en_conflit_ne_change_rien(ressources: RessourcesOutils, distant: Path) -> None:
    run(GitPreparer(ressources).executer({}, CTX))
    principal = ressources.dossier_travail("web") / "depots" / "projet"
    sa1, sa2 = _mission(ressources, "c1"), _mission(ressources, "c2")
    run(_travailler(sa1, "README.md", "# Un\n"))
    run(_travailler(sa2, "README.md", "# Deux\n"))
    run(cloturer_arbres_git(sa1))
    run(cloturer_arbres_git(sa2))
    integrer = GitIntegrer(ressources)
    for branche in ("estran/sa-c1", "estran/sa-c2"):
        run(GitEtat(ressources).executer({"branche": branche}, CTX))
    run(integrer.executer({"branche": "estran/sa-c1"}, CTX))
    with pytest.raises(ErreurPermanente, match=r"conflits dans README\.md"):
        run(integrer.executer({"branche": "estran/sa-c2"}, CTX))
    assert (principal / "README.md").read_text() == "# Un\n"
    assert "(aucun)" in run(GitEtat(ressources).executer({}, CTX)).split("fichiers_modifies")[1]


def test_mission_sans_commit_et_depot_non_prepare(
    ressources: RessourcesOutils, distant: Path
) -> None:
    sa = _mission(ressources, "vide")
    with pytest.raises(ErreurPermanente, match="doit appeler git_preparer"):
        run(GitPreparer(sa).executer({}, CTX))
    run(GitPreparer(ressources).executer({}, CTX))
    run(GitPreparer(sa).executer({}, CTX))
    arbre = ressources.dossier_travail("web") / "depots" / "projet--vide"
    (arbre / "brouillon.txt").write_text("x", encoding="utf-8")
    resume = run(cloturer_arbres_git(sa))
    # Pas de commit : la branche éphémère est supprimée, le travail perdu est signalé.
    assert resume == [
        {"depot": "projet", "branche": None, "depart": resume[0]["depart"], "commits": [],
         "fichiers": [], "non_enregistre": True}
    ]  # fmt: skip
    assert not arbre.exists()
    assert "estran/sa-vide" not in run(GitEtat(ressources).executer({}, CTX))
    with pytest.raises(ErreurPermanente, match="introuvable"):
        run(GitEtat(ressources).executer({"branche": "estran/sa-vide"}, CTX))
    with pytest.raises(ErreurPermanente, match="seules les branches"):
        run(GitEtat(ressources).executer({"branche": "estran/C1"}, CTX))


def test_nettoyage_force_apres_arret(ressources: RessourcesOutils, distant: Path) -> None:
    run(GitPreparer(ressources).executer({}, CTX))
    sa = _mission(ressources, "tuee")
    run(_travailler(sa, "c.txt", "c\n"))
    assert nettoyer_arbres_mission(ressources.dossier_agent, "tuee") == 1
    assert not (ressources.dossier_travail("web") / "depots" / "projet--tuee").exists()
    # La branche et ses commits restent : le parent peut encore l'intégrer.
    run(GitEtat(ressources).executer({"branche": "estran/sa-tuee"}, CTX))
    assert "intégrée" in run(GitIntegrer(ressources).executer({"branche": "estran/sa-tuee"}, CTX))
