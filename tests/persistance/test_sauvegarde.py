"""Dépôt d'état et points de sauvegarde (étape 1.7 : ET-VER-01 à 04, ET-SAV-01 à 05)."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from dulwich.repo import Repo
from sqlalchemy.orm import Session, sessionmaker

from estran.cli import main
from estran.persistance import DossierDonnees, MagasinObjets, fabrique_sessions, initialiser
from estran.persistance.migration import Base, etat, migrer
from estran.persistance.sauvegarde import (
    AgentsActifs,
    DepotGit,
    ErreurRestauration,
    IdentiteMachine,
    PointEnCours,
    PointsSauvegarde,
    Restauration,
    ScannerSecrets,
    SecretsDetectes,
    VerrouInstance,
    VerrouOccupe,
    VerrouPerime,
)
from estran.persistance.sauvegarde.manifeste import Manifeste
from estran.persistance.sauvegarde.points import nom_etiquette
from estran.persistance.schema.agent import Action, Boucle, Carte, Objet, Projet, Tour

MACHINE = IdentiteMachine("01MACHINEICI0000000000000A", "ici", "linux")
AUTRE = IdentiteMachine("01MACHINEAILLEURS000000000", "ailleurs", "windows")


@pytest.fixture
def donnees(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["alpha", "beta"])
    return d


@pytest.fixture
def config(tmp_path: Path) -> Path:
    dossier = tmp_path / "config"
    dossier.mkdir()
    (dossier / "estran.yaml").write_text(
        "version_format: 1\ncanaux:\n  telegram:\n    secret_jeton: telegram_jeton\n",
        encoding="utf-8",
    )
    return dossier


@pytest.fixture
def points(donnees: DossierDonnees, config: Path, tmp_path: Path) -> PointsSauvegarde:
    return PointsSauvegarde(
        donnees, tmp_path / "etat-estran", dossier_config=config, machine=MACHINE
    )


@contextlib.contextmanager
def session(donnees: DossierDonnees, agent: str = "alpha") -> Iterator[Session]:
    fabrique: sessionmaker[Session] = fabrique_sessions(donnees.agent_db(agent))
    try:
        with fabrique() as s:
            yield s
    finally:
        fabrique.kw["bind"].dispose()


def peupler(donnees: DossierDonnees, agent: str = "alpha") -> dict[str, str]:
    magasin = MagasinObjets(donnees.objets)
    resultat = magasin.deposer("résultat d'outil".encode())
    asset = magasin.deposer(b"\x89PNG\r\n binaire")
    with session(donnees, agent) as s:
        projet = Projet(nom="Estran", dossiers_autorises=["/b", "/a"])
        s.add(projet)
        s.flush()
        carte = Carte(projet_id=projet.id, titre="Écrire la 1.7", criteres=["tests verts"])
        s.add(carte)
        s.flush()
        s.add_all(
            [
                Objet(empreinte=resultat, taille=18, nature="resultat"),
                Objet(empreinte=asset, taille=15, nature="asset", type_media="image/png"),
            ]
        )
        boucle = Boucle(carte_id=carte.id, debut=datetime.now(UTC))
        s.add(boucle)
        s.flush()
        s.add_all(
            [
                Action(boucle_id=boucle.id, outil="web", cle_idempotence="a1", statut="faite"),
                Action(boucle_id=boucle.id, outil="mail", cle_idempotence="a2", statut="inconnue"),
            ]
        )
        s.commit()
        return {"carte": carte.id, "boucle": boucle.id, "resultat": resultat, "asset": asset}


def fichiers_donnees(depot: Path) -> dict[str, bytes]:
    return {
        p.relative_to(depot).as_posix(): p.read_bytes()
        for p in sorted(depot.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(depot).parts and p.name != "manifest.yaml"
    }


# --- export ------------------------------------------------------------------------------------


# EF-VER-02 : l'état (configuration, kanban, boucles ; mémoire et bible plus bas) part dans
# un dépôt d'état Git distinct du code.
def test_et_sav_01_point_complet_arborescence_et_etiquette(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    """EF-MOD-09 : le kanban exporté en JSON lisible (une carte par fichier)."""
    ids = peupler(donnees)
    r = points.creer("Premier point !")
    depot = points.chemin_depot

    assert (
        r.complet
        and r.etiquette.startswith("sauvegarde/")
        and r.etiquette.endswith("-premier-point")
    )
    assert (depot / f"agents/alpha/kanban/cartes/{ids['carte']}.json").is_file()
    assert (depot / "agents/alpha/kanban/projets.jsonl").is_file()
    mois = datetime.now(UTC).strftime("%Y-%m")
    assert (depot / f"agents/alpha/boucles/{mois}/action.jsonl").is_file()
    assert (depot / "config/estran.yaml").is_file()
    carte = json.loads((depot / f"agents/alpha/kanban/cartes/{ids['carte']}.json").read_text())
    assert carte["titre"] == "Écrire la 1.7" and carte["criteres"] == ["tests verts"]

    repo = Repo(str(depot))
    assert repo.refs[b"HEAD"].decode() == r.commit
    assert f"refs/tags/{r.etiquette}".encode() in repo.refs
    assert repo.refs.get_symrefs()[b"HEAD"] == b"refs/heads/main"
    repo.close()

    manifeste = Manifeste.lire(depot)
    assert manifeste is not None
    assert (
        manifeste.bases["agents/alpha"].revision
        == etat(donnees.agent_db("alpha"), Base.AGENT).cible
    )
    assert manifeste.machine["id"] == MACHINE.id
    assert manifeste.objets["nombre"] == 2

    [info] = points.lister()
    assert info.commit == r.commit and info.etiquette == r.etiquette


def test_et_ver_03_objets_en_pointeurs_lfs(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    ids = peupler(donnees)
    points.creer()
    depot = points.chemin_depot
    asset = depot / f"assets/sha256/{ids['asset'][:2]}/{ids['asset'][2:]}"
    archive = depot / f"archive/sha256/{ids['resultat'][:2]}/{ids['resultat'][2:]}"
    assert asset.read_text().startswith("version https://git-lfs.github.com/spec/v1")
    assert f"oid sha256:{ids['resultat']}" in archive.read_text()
    lfs = depot / ".git/lfs/objects" / ids["asset"][:2] / ids["asset"][2:4] / ids["asset"]
    assert lfs.read_bytes() == b"\x89PNG\r\n binaire"
    attributs = (depot / ".gitattributes").read_text()
    assert "assets/** filter=lfs" in attributs and "archive/** filter=lfs" in attributs
    assert "*.db" in (depot / ".gitignore").read_text()


def test_et_ver_01_meme_etat_memes_fichiers(
    donnees: DossierDonnees, config: Path, tmp_path: Path
) -> None:
    peupler(donnees)
    un = PointsSauvegarde(donnees, tmp_path / "un", dossier_config=config, machine=MACHINE)
    deux = PointsSauvegarde(donnees, tmp_path / "deux", dossier_config=config, machine=MACHINE)
    un.creer()
    deux.creer(complet=True)
    assert fichiers_donnees(tmp_path / "un") == fichiers_donnees(tmp_path / "deux")
    for contenu in fichiers_donnees(tmp_path / "un").values():
        assert b"\r\n" not in contenu or not contenu.startswith(b"{")


def test_et_sav_02_export_incremental(points: PointsSauvegarde, donnees: DossierDonnees) -> None:
    ids = peupler(donnees)
    points.creer("un")
    depot = points.chemin_depot
    projets = depot / "agents/alpha/kanban/projets.jsonl"
    date_projets = projets.stat().st_mtime_ns

    with session(donnees) as s:
        carte = s.get(Carte, ids["carte"])
        assert carte is not None
        carte.titre = "Titre modifié"
        s.commit()
    r = points.creer("deux")

    assert not r.complet
    assert projets.stat().st_mtime_ns == date_projets  # fichier non concerné : pas réécrit
    assert (
        "Titre modifié" in (depot / f"agents/alpha/kanban/cartes/{ids['carte']}.json").read_text()
    )
    assert "alpha : kanban (1)" in r.resume
    # L'incrémental donne exactement le même résultat qu'un export complet.
    complet = PointsSauvegarde(
        donnees, depot.parent / "complet", dossier_config=points.dossier_config, machine=MACHINE
    )
    complet.creer(complet=True)
    assert fichiers_donnees(depot) == fichiers_donnees(depot.parent / "complet")


def test_et_sav_02_suppressions_suivies(points: PointsSauvegarde, donnees: DossierDonnees) -> None:
    ids = peupler(donnees)
    points.creer("un")
    with session(donnees) as s:
        boucle = s.get(Boucle, ids["boucle"])
        assert boucle is not None
        projet_id = s.get(Carte, ids["carte"]).projet_id  # type: ignore[union-attr]
        autre = Carte(projet_id=projet_id, titre="éphémère")
        s.add(autre)
        s.commit()
        autre_id = autre.id
    points.creer("deux")
    fichier = points.chemin_depot / f"agents/alpha/kanban/cartes/{autre_id}.json"
    assert fichier.is_file()
    with session(donnees) as s:
        s.delete(s.get(Carte, autre_id))
        action = s.query(Action).filter_by(cle_idempotence="a2").one()
        s.delete(action)
        s.commit()
    r = points.creer("trois")
    assert not fichier.exists()
    mois = datetime.now(UTC).strftime("%Y-%m")
    actions = (points.chemin_depot / f"agents/alpha/boucles/{mois}/action.jsonl").read_text()
    assert "a2" not in actions and "a1" in actions
    assert r.fichiers_supprimes == 1
    changements = points.comparer("deux", r.etiquette)
    assert {(c.type, c.chemin.split("/")[-1]) for c in changements} == {
        ("suppression", f"{autre_id}.json"),
        ("modification", "action.jsonl"),
    }


def test_export_complet_si_depot_modifie_a_la_main(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    peupler(donnees)
    points.creer("un")
    depot = DepotGit.ouvrir(points.chemin_depot)
    (points.chemin_depot / "notes.txt").write_text("à la main\n")
    depot.committer(["notes.txt"], "commit manuel")
    depot.fermer()
    assert points.creer("deux").complet


def test_et_sav_01_pause_limitee_aux_copies(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    peupler(donnees)
    journal: list[str] = []

    @contextlib.contextmanager
    def pause() -> Iterator[None]:
        journal.append("pause")
        yield
        journal.append("reprise")

    r = points.creer(pause=pause)
    assert journal == ["pause", "reprise"]
    assert r.duree_pause_ms < 5000


def test_un_seul_point_a_la_fois(points: PointsSauvegarde, donnees: DossierDonnees) -> None:
    points.creer()
    verrou = points.chemin_depot / ".git" / "estran-point.lock"
    verrou.touch()
    with pytest.raises(PointEnCours):
        points.creer()
    verrou.unlink()


def test_nom_etiquette_compatible_git() -> None:
    date = datetime(2026, 12, 8, 21, 0, tzinfo=UTC)
    assert nom_etiquette(date, "Avant la mise à jour ~v2..") == (
        "sauvegarde/20261208T210000Z-avant-la-mise-a-jour-v2"
    )
    assert nom_etiquette(date, "***") == "sauvegarde/20261208T210000Z-point"


# --- secrets -----------------------------------------------------------------------------------


def test_et_ver_04_secret_bloque_l_export(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    ids = peupler(donnees)
    points.creer("propre")
    tete = DepotGit.ouvrir(points.chemin_depot)
    commit_avant = tete.tete()
    tete.fermer()
    with session(donnees) as s:
        carte = s.get(Carte, ids["carte"])
        assert carte is not None
        carte.description = "clé : sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
        s.commit()

    with pytest.raises(SecretsDetectes) as erreur:
        points.creer("fuite")
    assert "sk-ant" not in str(erreur.value)  # la valeur n'est jamais affichée
    [detection] = erreur.value.detections
    assert detection.chemin.endswith(f"{ids['carte']}.json")
    carte_exportee = points.chemin_depot / f"agents/alpha/kanban/cartes/{ids['carte']}.json"
    assert "sk-ant" not in carte_exportee.read_text()  # rien n'a été écrit
    depot = DepotGit.ouvrir(points.chemin_depot)
    assert depot.tete() == commit_avant
    depot.fermer()

    # Faux positif assumé : l'empreinte autorisée lève le blocage.
    (points.chemin_depot / ".secrets-autorises").write_text(f"{detection.empreinte}  # test\n")
    assert points.creer("autorise").commit


def test_et_ver_04_secret_dans_un_objet(points: PointsSauvegarde, donnees: DossierDonnees) -> None:
    peupler(donnees)
    fuite = MagasinObjets(donnees.objets).deposer(
        b"token ghp_abcdefghijklmnopqrstuvwxyz0123456789AB"
    )
    with session(donnees) as s:
        s.add(Objet(empreinte=fuite, taille=46, nature="resultat"))
        s.commit()
    with pytest.raises(SecretsDetectes) as erreur:
        points.creer()
    assert erreur.value.detections[0].chemin.startswith("archive/")


# --- restauration ------------------------------------------------------------------------------


def test_et_sav_03_restauration_complete(points: PointsSauvegarde, donnees: DossierDonnees) -> None:
    ids = peupler(donnees)
    premier = points.creer("premier")
    with session(donnees) as s:
        carte = s.get(Carte, ids["carte"])
        assert carte is not None
        carte.titre = "après le point"
        s.add(Carte(projet_id=carte.projet_id, titre="nouvelle"))
        boucle = s.get(Boucle, ids["boucle"])
        s.add(Action(boucle_id=boucle.id, outil="publier", cle_idempotence="a3", statut="faite"))  # type: ignore[union-attr]
        s.commit()
    peupler(donnees, "beta")
    points.creer("second")
    # Objet perdu du magasin : la restauration le reprend dans le dépôt (Git LFS).
    MagasinObjets(donnees.objets).chemin(ids["asset"]).unlink()

    restauration = Restauration(points)
    apercu = restauration.apercu(premier.etiquette)
    # EF-SAV-07 : actions faites depuis le point, sur tous les agents restaurés.
    assert sorted((a.agent, a.outil) for a in apercu.actions_faites_depuis) == [
        ("alpha", "publier"),
        ("beta", "web"),
    ]
    assert [(a.outil, a.statut) for a in apercu.actions_a_verifier] == [("mail", "inconnue")]

    rapport = restauration.restaurer(premier.etiquette)

    with session(donnees) as s:
        assert [c.titre for c in s.query(Carte)] == ["Écrire la 1.7"]
        assert s.query(Action).count() == 2
    with session(donnees, "beta") as s:
        assert s.query(Carte).count() == 0  # beta était vide au premier point
    assert MagasinObjets(donnees.objets).verifier(ids["asset"])
    assert rapport.objets_restaures == 1
    assert [a.outil for a in rapport.actions_a_verifier] == ["mail"]  # ET-SAV-04
    assert rapport.point_avant is not None and rapport.point_apres is not None
    assert (rapport.anciennes_donnees / "agents/alpha/agent.db").is_file()
    # La liste des points survit à la restauration et s'enrichit des points automatiques.
    noms = [p.nom for p in points.lister()]
    assert noms[2:] == ["second", "premier"]
    assert noms[0].startswith("apres-restauration") and noms[1].startswith("avant-restauration")
    # L'état d'avant reste restaurable.
    Restauration(points).restaurer(rapport.point_avant.etiquette)
    with session(donnees) as s:
        assert sorted(c.titre for c in s.query(Carte)) == ["après le point", "nouvelle"]


def test_ef_sav_06_restauration_d_un_seul_agent(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    peupler(donnees, "alpha")
    point = points.creer("un")
    peupler(donnees, "beta")
    with session(donnees) as s:
        s.query(Action).delete()
        s.commit()
    Restauration(points).restaurer(point.etiquette, agents=["alpha"])
    with session(donnees) as s:
        assert s.query(Action).count() == 2
    with session(donnees, "beta") as s:
        assert s.query(Carte).count() == 1  # beta n'est pas touché
    with pytest.raises(ErreurRestauration, match="absent"):
        Restauration(points).apercu(point.etiquette, ["gamma"])


def test_ef_mig_04_integrite_controlee(points: PointsSauvegarde, donnees: DossierDonnees) -> None:
    ids = peupler(donnees)
    point = points.creer("un")
    # Un fichier du point est altéré à la main, sans mise à jour du manifeste.
    chemin = f"agents/alpha/kanban/cartes/{ids['carte']}.json"
    fichier = points.chemin_depot / chemin
    fichier.write_text(fichier.read_text().replace("Écrire", "Falsifier"), encoding="utf-8")
    depot = DepotGit.ouvrir(points.chemin_depot)
    falsifie = depot.committer([chemin], "falsification")
    depot.fermer()
    avant = donnees.agent_db("alpha").read_bytes()

    with pytest.raises(ErreurRestauration, match="intégrité"):
        Restauration(points).restaurer(falsifie)
    assert donnees.agent_db("alpha").read_bytes() == avant  # installation intacte
    Restauration(points).restaurer(point.etiquette)  # le vrai point reste restaurable


def test_ef_mig_03_point_d_un_ancien_schema(tmp_path: Path, config: Path) -> None:
    """Point pris avant migration (crochet) puis restauré : les migrations sont rejouées."""
    d = DossierDonnees(tmp_path / "ancien")
    d.creer()
    migrer(d.commun_db, Base.COMMUN, cible="0001")
    migrer(d.agent_db("alpha"), Base.AGENT, cible="0002")
    with closing(sqlite3.connect(d.agent_db("alpha"))) as c:
        c.execute(
            "INSERT INTO projet (id, cree_le, modifie_le, version_schema, nom, statut, "
            "dossiers_autorises) VALUES ('01PROJET00000000000000000A', "
            "'2026-12-01T10:00:00.000000Z', '2026-12-01T10:00:00.000000Z', 2, 'Ancien', "
            "'actif', '[]')"
        )
        c.commit()
    points = PointsSauvegarde(d, tmp_path / "etat", dossier_config=config, machine=MACHINE)

    initialiser(d, avant=points.crochet_avant_migration())

    [point] = points.lister()
    assert point.declencheur == "avant_migration"
    manifeste = Manifeste.lire(tmp_path / "etat")
    assert manifeste is not None
    assert manifeste.bases["agents/alpha"].revision == "0002"
    assert manifeste.bases["commun"].revision == "0001"

    Restauration(points).restaurer(point.etiquette)
    assert etat(d.agent_db("alpha"), Base.AGENT).a_jour
    assert etat(d.commun_db, Base.COMMUN).a_jour
    with session(d) as s:
        assert [p.nom for p in s.query(Projet)] == ["Ancien"]


def test_format_plus_recent_refuse(points: PointsSauvegarde, donnees: DossierDonnees) -> None:
    points.creer()
    manifeste = points.chemin_depot / "manifest.yaml"
    manifeste.write_text(manifeste.read_text().replace("format: 1", "format: 99"))
    depot = DepotGit.ouvrir(points.chemin_depot)
    commit = depot.committer(["manifest.yaml"], "futur")
    depot.fermer()
    with pytest.raises(ErreurRestauration, match="plus récente"):
        Restauration(points).restaurer(commit)


# --- verrou d'instance -------------------------------------------------------------------------


def test_et_sav_05_verrou_d_instance(tmp_path: Path) -> None:
    ici = VerrouInstance(tmp_path, "alpha", MACHINE)
    ailleurs = VerrouInstance(tmp_path, "alpha", AUTRE)
    info = ici.acquerir()
    assert info.machine_id == MACHINE.id and not info.perime()
    assert ici.renouveler().echeance >= info.echeance
    with pytest.raises(VerrouOccupe, match="ici"):
        ailleurs.acquerir()
    with pytest.raises(VerrouOccupe):
        ailleurs.renouveler()

    # Bail expiré : reprise seulement après confirmation.
    expire = VerrouInstance(tmp_path, "beta", MACHINE, duree=timedelta(seconds=-1))
    expire.acquerir()
    with pytest.raises(VerrouPerime):
        VerrouInstance(tmp_path, "beta", AUTRE).acquerir()
    repris = VerrouInstance(tmp_path, "beta", AUTRE).acquerir(reprendre_perime=True)
    assert repris.machine_id == AUTRE.id

    ailleurs.liberer()  # ne libère pas le verrou d'une autre machine
    assert ici.lire() is not None
    ici.liberer()
    assert ici.lire() is None


def test_identite_machine_stable(tmp_path: Path) -> None:
    assert IdentiteMachine.charger(tmp_path).id == IdentiteMachine.charger(tmp_path).id


def test_verrou_voyage_avec_le_point_et_bloque_la_restauration(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    peupler(donnees)
    verrou = VerrouInstance(points.chemin_depot, "alpha", MACHINE)
    verrou.acquerir()
    point = points.creer()
    depot = DepotGit.ouvrir(points.chemin_depot)
    assert depot.lire_fichier(point.commit, "agents/alpha/instance.lock") is not None
    depot.fermer()

    with pytest.raises(AgentsActifs, match="alpha"):
        Restauration(points).restaurer(point.etiquette)
    Restauration(points).restaurer(point.etiquette, agents_arretes=True)
    verrou.liberer()
    r = points.creer("libere")
    depot = DepotGit.ouvrir(points.chemin_depot)
    assert depot.lire_fichier(r.commit, "agents/alpha/instance.lock") is None
    depot.fermer()


# --- ligne de commande -------------------------------------------------------------------------


def test_cli_sauvegarde(
    donnees: DossierDonnees, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    peupler(donnees)
    fichier = tmp_path / "config" / "estran.yaml"
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text("depot_etat:\n  chemin: etat\n", encoding="utf-8")
    base = ["--racine", str(donnees.racine), "--fichier", str(fichier)]

    assert main(["sauvegarde", "creer", "--nom", "depuis la CLI", *base]) == 0
    sortie = capsys.readouterr().out
    assert "sauvegarde/" in sortie and "export complet" in sortie
    assert (donnees.racine / "etat" / "manifest.yaml").is_file()

    assert main(["sauvegarde", "lister", *base]) == 0
    etiquette = capsys.readouterr().out.split("\t")[2]
    assert etiquette.endswith("depuis-la-cli")

    assert main(["sauvegarde", "restaurer", etiquette, "--oui", *base]) == 0
    sortie = capsys.readouterr().out
    assert "Restauration terminée" in sortie and "mail" in sortie

    assert main(["sauvegarde", "comparer", etiquette, etiquette, *base]) == 0
    assert "Aucune différence" in capsys.readouterr().out
    assert main(["sauvegarde", "verrous", *base]) == 0
    assert main(["sauvegarde", "restaurer", "inexistant", "--oui", *base]) == 1


def test_cli_initialiser_prend_un_point_avant_migration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    racine = tmp_path / "donnees"
    d = DossierDonnees(racine)
    d.creer()
    migrer(d.commun_db, Base.COMMUN, cible="0001")
    fichier = tmp_path / "estran.yaml"
    fichier.write_text("version_format: 1\n", encoding="utf-8")
    assert main(["donnees", "initialiser", "--racine", str(racine), "--fichier", str(fichier)]) == 0
    capsys.readouterr()
    depot = DepotGit.ouvrir(racine / "etat-estran")
    assert [e.nom.split("-", 1)[1] for e in depot.etiquettes()] == ["avant-migration-0001"]
    depot.fermer()


# --- scanner -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texte",
    [
        "cle = sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx",
        "AKIAABCDEFGHIJKLMNOP",
        '{"password": "Tr0ub4dor&3x"}',
        "mot_de_passe=hunter2hunter2",
        "https://compte:S3cretValeur@example.org/depot.git",
        "jeton 8Kx2mQ9vR4tL7wZ1pN6bY3cF5hJ0sD8gA2eU",
        "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawZ",
        # Un champ d'identifiant n'excuse que l'entropie : une clé connue reste bloquée, et
        # un champ quelconque reste soumis à l'entropie.
        '{"id": "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx"}',
        '{"api_key": "Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD"}',
        '{"identifiant_client": "Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD"}',
    ],
)
def test_scanner_detecte(texte: str) -> None:
    assert ScannerSecrets().scanner("f", texte)


@pytest.mark.parametrize(
    "texte",
    [
        "secret_jeton: telegram_jeton\nsecret_mot_de_passe: email_mot_de_passe",
        "agents/alpha/kanban/cartes/01M9BR4WSP5D8AW40T0A95PT12.json",
        "sha256: 506bdc241730fa3fe41fca8c07c02362721b4e007e68ec33358b089b02a7cd44",
        '{"id":"01M9BR4WSP5D8AW40T0A95PT12","titre":"Écrire la persistance"}',
        "password: changeme",
        "etiquette: sauvegarde/20261208T213529Z-apres-restauration-6d1fdf684c37",
        "etiquette: sauvegarde/20261208T213549Z-apres-restauration-0dbf764e27c4",
        # Clé d'idempotence d'une action, dans le journal et la bible (relevé en endurance).
        '{"cle_idempotence": "01M9FHT6TQM44AB2JTN18GZA2G-1-0-1265d73af2367e09"}',
        # Identifiants d'appel d'outil tirés au hasard par llama.cpp (essai sous Windows,
        # ADR 0058) : dans les tours, les points de reprise, et en JSON échappé.
        '{"appels_outils": [{"id": "Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD", "nom": "terminer"}]}',
        '{"role": "tool", "id_appel": "Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD"}',
        '"{\\"tool_call_id\\":\\"Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD\\"}"',
        "id: Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD",
        "réponse chatcmpl-Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD reçue",
        '{"signature": "EqQBCkgIARABGAIiQL2Xk9fP0qR7sT1uV3wY5zA8bC0dE2fG4hJ6kL8mN"}',
    ],
)
def test_scanner_ignore(texte: str) -> None:
    assert ScannerSecrets().scanner("f", texte) == []


def test_point_avec_identifiants_d_appel_llama_cpp(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    """Essai réel sous Windows (ADR 0058) : les identifiants d'appel d'outil de llama.cpp
    (32 caractères au hasard) bloquaient le point de fin de carte, dans ``tour.jsonl`` et dans
    les objets ``archive/`` (messages du tour, points de reprise)."""
    ids = peupler(donnees)
    appel = {"id": "Xa8kQ2mT9vR4tL7wZ1pN6bY3cF5hJ0sD", "nom": "terminer", "arguments": {}}
    messages = [
        {"role": "assistant", "contenu": "", "appels_outils": [appel], "id_appel": None},
        {"role": "tool", "contenu": "ok", "appels_outils": [], "id_appel": appel["id"]},
    ]
    brut = json.dumps(messages).encode()
    contexte = json.dumps({"messages": messages}, indent=1).encode()
    magasin = MagasinObjets(donnees.objets)
    e_messages, e_contexte = magasin.deposer(brut), magasin.deposer(contexte)
    with session(donnees) as s:
        s.add_all([
            Objet(empreinte=e_messages, taille=len(brut), nature="tour"),
            Objet(empreinte=e_contexte, taille=len(contexte), nature="point_reprise"),
            Tour(boucle_id=ids["boucle"], rang=1, messages=e_messages, appels_outils=[appel]),
        ])  # fmt: skip
        s.commit()
    assert points.creer("fin de carte", type="auto", declencheur="fin_de_carte").commit
    assert points.dernier_echec() is None


def test_echec_note_puis_efface_au_point_suivant(
    points: PointsSauvegarde, donnees: DossierDonnees
) -> None:
    ids = peupler(donnees)
    with session(donnees) as s:
        carte = s.get(Carte, ids["carte"])
        assert carte is not None
        carte.description = "jeton 8Kx2mQ9vR4tL7wZ1pN6bY3cF5hJ0sD8gA2eU"
        s.commit()
    with pytest.raises(SecretsDetectes):
        points.creer("fin de carte", type="auto", declencheur="fin_de_carte", agent="alpha")
    echec = points.dernier_echec()
    assert echec is not None
    assert (echec["declencheur"], echec["agent"], echec["detections_total"]) == (
        "fin_de_carte", "alpha", 1,
    )  # fmt: skip
    assert "8Kx2m" not in json.dumps(echec)
    [detection] = echec["detections"]
    assert points.autoriser([detection["empreinte"]], "essai\n# injecté") == 1
    assert points.autoriser([detection["empreinte"].upper()]) == 0  # déjà connue
    with pytest.raises(ValueError):
        points.autoriser(["abc"])
    lignes = (points.chemin_depot / ".secrets-autorises").read_text().splitlines()
    assert len(lignes) == 1 and lignes[0].startswith(detection["empreinte"])
    assert points.creer("reprise").commit
    assert points.dernier_echec() is None


def test_scanner_autorisations_et_binaire() -> None:
    [d] = ScannerSecrets().scanner("f", "AKIAABCDEFGHIJKLMNOP")
    assert ScannerSecrets([d.empreinte]).scanner("f", "AKIAABCDEFGHIJKLMNOP") == []
    assert ScannerSecrets().scanner_octets("f", b"\xff\xfeAKIAABCDEFGHIJKLMNOP") == []


def test_ef_mig_migration_vers_une_autre_machine(
    points: PointsSauvegarde, donnees: DossierDonnees, config: Path, tmp_path: Path
) -> None:
    """Copier le dépôt d'état sur une machine neuve, puis restaurer : même état exact."""
    import shutil

    ids = peupler(donnees)
    VerrouInstance(points.chemin_depot, "alpha", MACHINE).acquerir()
    point = points.creer("migration")

    neuve = DossierDonnees(tmp_path / "machine-neuve")
    initialiser(neuve)
    shutil.copytree(points.chemin_depot, tmp_path / "machine-neuve" / "etat")
    ailleurs = PointsSauvegarde(
        neuve, tmp_path / "machine-neuve" / "etat", dossier_config=config, machine=AUTRE
    )
    Restauration(ailleurs).restaurer("migration")

    with session(neuve) as s:
        assert [c.id for c in s.query(Carte)] == [ids["carte"]]
    assert MagasinObjets(neuve.objets).verifier(ids["asset"])
    # Le verrou de l'ancienne machine a voyagé : l'agent ne démarre pas ici sans accord.
    with pytest.raises(VerrouOccupe):
        VerrouInstance(ailleurs.chemin_depot, "alpha", AUTRE).acquerir()
    assert point.commit


def test_memoire_et_bible_sauvegardees_puis_restaurees(
    points: PointsSauvegarde, donnees: DossierDonnees, tmp_path: Path
) -> None:
    """Lot 2 (ADR 0016) : bible par mois, mémoire et file du curateur dans le dépôt d'état.

    EF-MOD-09 : mémoire et bible exportées en JSONL (format ouvert) puis réimportées ; le
    kanban l'est dans ``test_et_sav_01_…``, les index se reconstruisent depuis les sources
    déclarées (``test_sources_rag_inscrites_pour_la_reconstruction``).
    """
    import asyncio

    from estran.interfaces.types import EntreeBible, EtageMemoire, Souvenir
    from estran.modules.memoire import BibleSQLite, MemoireSQLite

    base = donnees.agent_db("alpha")
    memoire, bible = MemoireSQLite(base), BibleSQLite(base)
    try:
        souvenir = asyncio.run(
            memoire.ecrire(Souvenir(etage=EtageMemoire.TRANSPROJET, contenu="Tutoyer."))
        )
        entree = asyncio.run(bible.ajouter(EntreeBible(projet="Estran", enonce="Python 3.12")))
    finally:
        memoire.fermer()
        bible.fermer()
    point = points.creer("lot2")
    depot = tmp_path / "etat-estran"
    fichiers = fichiers_donnees(depot)
    mois = (entree.date or datetime.now(UTC)).strftime("%Y-%m")
    assert f"agents/alpha/bible/{mois}.jsonl" in fichiers
    assert "Tutoyer." in fichiers["agents/alpha/memoire/souvenirs.jsonl"].decode()
    # L'index des vecteurs est reconstructible : il n'est pas sauvegardé.
    assert not any("memoire_index" in f for f in fichiers)

    memoire = MemoireSQLite(base)
    try:
        asyncio.run(memoire.supprimer(souvenir.id))
    finally:
        memoire.fermer()
    Restauration(points).restaurer(point.etiquette)
    memoire = MemoireSQLite(base)
    try:
        lu = asyncio.run(memoire.lire(souvenir.id))
        assert lu is not None and lu.contenu == "Tutoyer."
    finally:
        memoire.fermer()


def test_config_agents_d_sauvegardee_restauree_et_precedent_ignore(
    points: PointsSauvegarde, donnees: DossierDonnees, tmp_path: Path
) -> None:
    assert points.dossier_config is not None
    agents_d = points.dossier_config / "agents.d"
    agents_d.mkdir(parents=True, exist_ok=True)
    (agents_d / "test.yaml").write_text("titre: Agent test\nrole: codeur\n", encoding="utf-8")
    precedent = points.dossier_config / ".precedent"
    precedent.mkdir(parents=True, exist_ok=True)
    (precedent / "ancien.yaml").write_text("secret: ignore\n", encoding="utf-8")

    point = points.creer("avec-agents-d")
    fichiers = fichiers_donnees(points.chemin_depot)
    assert "config/agents.d/test.yaml" in fichiers
    assert not any(".precedent" in f for f in fichiers)

    # Restauration dans un dossier config neuf : config/agents.d/test.yaml est restauré intact.
    neuve = DossierDonnees(tmp_path / "restauree")
    initialiser(neuve, ["alpha"])
    config_neuve = tmp_path / "config-neuve"
    config_neuve.mkdir()
    points_neuf = PointsSauvegarde(
        neuve, points.chemin_depot, dossier_config=config_neuve, machine=MACHINE
    )
    Restauration(points_neuf).restaurer(point.etiquette, avec_config=True)
    assert (config_neuve / "agents.d" / "test.yaml").read_text(encoding="utf-8") == (
        "titre: Agent test\nrole: codeur\n"
    )
    assert not (config_neuve / ".precedent").exists()
