"""Synchronisation du dépôt d'état et chiffrement du miroir (EF-VER-06, EF-VER-07, ADR 0041)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from dulwich.repo import Repo

from estran.core.config import ConfigDepotEtat, FrequenceSynchro
from estran.interfaces.types import EntreeBible, EtageMemoire, Souvenir
from estran.modules.coffre import CoffreCompose, CoffreFichier
from estran.modules.memoire import BibleSQLite, MemoireSQLite
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import PointsSauvegarde
from estran.persistance.sauvegarde.chiffrement import (
    ENTETE,
    Chiffreur,
    ErreurChiffrement,
    chemin_chiffre,
)
from estran.persistance.sauvegarde.distant import (
    ClientLFSDossier,
    ClientLFSHttp,
    Distant,
    DistantDiverge,
    ErreurDistant,
    EtatSynchro,
    PhraseRequise,
    Synchronisation,
    cloner,
    verifier_adresse,
    verifier_github,
)
from estran.persistance.sauvegarde.reglages_distant import (
    ReglagesDistant,
    envoi_du,
    relier,
    resume,
    synchronisation,
)

sys.path.insert(0, str(Path(__file__).parent))
from test_sauvegarde import MACHINE, peupler


@pytest.fixture
def installation(tmp_path: Path) -> PointsSauvegarde:
    donnees = DossierDonnees(tmp_path / "donnees")
    initialiser(donnees, ["alpha"])
    config = tmp_path / "config"
    config.mkdir()
    (config / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")
    peupler(donnees)
    base = donnees.agent_db("alpha")
    memoire, bible = MemoireSQLite(base), BibleSQLite(base)
    try:
        asyncio.run(memoire.ecrire(Souvenir(etage=EtageMemoire.TRANSPROJET, contenu="Tutoyer.")))
        asyncio.run(bible.ajouter(EntreeBible(projet="Estran", enonce="Python 3.12 secret")))
    finally:
        memoire.fermer()
        bible.fermer()
    points = PointsSauvegarde(donnees, tmp_path / "etat", dossier_config=config, machine=MACHINE)
    points.creer("premier")
    return points


def refs(chemin: Path) -> dict[bytes, bytes]:
    with Repo(str(chemin)) as repo:
        return {
            r: repo.refs[r]
            for r in repo.refs.allkeys()
            if r == b"refs/heads/main" or r.startswith(b"refs/tags/")
        }


def contenu(depot: Path, chemin: str, ref: bytes = b"refs/heads/main") -> bytes:
    with Repo(str(depot)) as repo:
        arbre = repo[repo[repo.refs[ref]].tree]
        for partie in chemin.split("/"):
            arbre = repo[arbre[partie.encode()][1]]
        return arbre.as_raw_string()


def fichiers(depot: Path) -> list[str]:
    with Repo(str(depot)) as repo:
        commit = repo[repo.refs[b"refs/heads/main"]]
        return sorted(e.path.decode() for e in repo.object_store.iter_tree_contents(commit.tree))


# --- chiffrement -------------------------------------------------------------------------------


def test_ef_ver_06_phrase_de_recuperation() -> None:
    chiffreur = Chiffreur.generer()
    phrase = chiffreur.phrase()
    assert len(phrase.split("-")) == 14
    relu = Chiffreur.depuis_phrase(phrase.lower().replace("-", " "))
    assert relu.empreinte() == chiffreur.empreinte()
    fautive = phrase[:5] + ("A" if phrase[5] != "A" else "B") + phrase[6:]
    with pytest.raises(ErreurChiffrement, match="incorrecte"):
        Chiffreur.depuis_phrase(fautive)


def test_chiffrement_deterministe_et_lie_au_chemin() -> None:
    chiffreur = Chiffreur.generer()
    a = chiffreur.chiffrer(b"Tutoyer.", "agents/a/memoire/souvenirs.jsonl")
    assert a == chiffreur.chiffrer(b"Tutoyer.", "agents/a/memoire/souvenirs.jsonl")
    assert a.startswith(ENTETE) and b"Tutoyer" not in a
    with pytest.raises(ErreurChiffrement):
        chiffreur.dechiffrer(a, "agents/b/memoire/souvenirs.jsonl")
    with pytest.raises(ErreurChiffrement):
        Chiffreur.generer().dechiffrer(a, "agents/a/memoire/souvenirs.jsonl")
    assert chemin_chiffre("agents/a/bible/2026-12.jsonl")
    assert chemin_chiffre("archive/sha256/ab/cdef")
    assert not chemin_chiffre("agents/a/kanban/cartes/x.json")
    assert not chemin_chiffre("assets/sha256/ab/cdef")


# --- envoi et clonage --------------------------------------------------------------------------


def test_ef_ver_07_envoi_vers_un_dossier_en_clair_puis_clone(
    installation: PointsSauvegarde, tmp_path: Path
) -> None:
    distant = Distant(str(tmp_path / "nas"))
    synchro = Synchronisation(installation.chemin_depot, distant)
    bilan = synchro.pousser()
    assert bilan.references == 2 and bilan.objets_lfs == 2 and not bilan.chiffre
    assert synchro.pousser().deja_a_jour

    clone = cloner(distant, tmp_path / "clone")
    assert not clone.chiffre and clone.objets_lfs == 2
    assert refs(tmp_path / "clone") == refs(installation.chemin_depot)
    assert b"Tutoyer." in contenu(tmp_path / "nas", "agents/alpha/memoire/souvenirs.jsonl")


def test_ef_ver_06_miroir_chiffre_et_retour_exact(
    installation: PointsSauvegarde, tmp_path: Path
) -> None:
    chiffreur = Chiffreur.generer()
    distant = Distant(str(tmp_path / "nas"))
    Synchronisation(installation.chemin_depot, distant, chiffreur=chiffreur).pousser()

    nas = tmp_path / "nas"
    memoire = contenu(nas, "agents/alpha/memoire/souvenirs.jsonl")
    assert memoire.startswith(ENTETE) and b"Tutoyer" not in memoire
    bible = [f for f in fichiers(nas) if "/bible/" in f]
    assert bible and b"secret" not in contenu(nas, bible[0])
    # Le kanban reste lisible ; le marqueur donne l'empreinte de la clé.
    assert b"1.7" in contenu(nas, next(f for f in fichiers(nas) if "/cartes/" in f))
    assert chiffreur.empreinte().encode() in contenu(nas, ".estran-chiffrement")
    # Les objets archivés sont chiffrés dans le magasin LFS du distant.
    objets = list((nas / "lfs" / "objects").rglob("*"))
    assert not any(o.is_file() and "résultat".encode() in o.read_bytes() for o in objets)

    with pytest.raises(PhraseRequise):
        cloner(distant, tmp_path / "sans-cle")
    assert not (tmp_path / "sans-cle").exists()
    with pytest.raises(ErreurChiffrement):
        cloner(distant, tmp_path / "mauvaise", chiffreur=Chiffreur.generer())
    clone = cloner(
        distant, tmp_path / "clone", chiffreur=Chiffreur.depuis_phrase(chiffreur.phrase())
    )
    assert clone.chiffre
    # Traduction inverse exacte : mêmes commits, mêmes étiquettes que sur l'ancienne machine.
    assert refs(tmp_path / "clone") == refs(installation.chemin_depot)
    assert ".estran-chiffrement" not in fichiers(tmp_path / "clone")


def test_envoi_incremental_et_reprise_depuis_le_clone(
    installation: PointsSauvegarde, tmp_path: Path
) -> None:
    chiffreur = Chiffreur.generer()
    distant = Distant(str(tmp_path / "nas"))
    Synchronisation(installation.chemin_depot, distant, chiffreur=chiffreur).pousser()
    cloner(distant, tmp_path / "clone", chiffreur=chiffreur)

    # L'ancienne machine crée un point : envoi incrémental.
    installation.creer("second", complet=True)
    bilan = Synchronisation(installation.chemin_depot, distant, chiffreur=chiffreur).pousser()
    assert bilan.references == 2 and not bilan.deja_a_jour

    # Le clone n'a pas ce point : son envoi est refusé, rien n'est écrasé.
    with pytest.raises(DistantDiverge):
        Synchronisation(tmp_path / "clone", distant, chiffreur=chiffreur).pousser()


def test_clone_d_un_dossier_vide_refuse(tmp_path: Path) -> None:
    (tmp_path / "vide").mkdir()
    Repo.init_bare(str(tmp_path / "vide"))
    with pytest.raises(ErreurDistant, match="aucun point"):
        cloner(Distant(str(tmp_path / "vide")), tmp_path / "clone")
    with pytest.raises(ErreurDistant, match="introuvable"):
        cloner(Distant(str(tmp_path / "absent")), tmp_path / "clone2")


# --- adresses et GitHub ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://github.com/a/b", "http://"),
        ("git@github.com:a/b.git", "https://"),
        ("https://moi:jeton@github.com/a/b", "identifiant"),
        ("", "vide"),
    ],
)
def test_adresses_refusees(url: str, message: str) -> None:
    with pytest.raises(ErreurDistant, match=message):
        verifier_adresse(url)


def test_adresses_acceptees() -> None:
    d = verifier_adresse("https://github.com/moi/etat-estran.git")
    assert d.github == ("moi", "etat-estran") and d.url_lfs.endswith("etat-estran.git/info/lfs")
    assert verifier_adresse("/mnt/nas/estran").github is None


def _github(reponse: httpx.Response) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda requete: reponse))


def test_et_ver_06_github_prive_exige() -> None:
    distant = Distant("https://github.com/moi/etat")
    with pytest.raises(ErreurDistant, match="public"):
        verifier_github(distant, "j", client=_github(httpx.Response(200, json={"private": False})))
    with pytest.raises(ErreurDistant, match="écrire"):
        verifier_github(
            distant,
            "j",
            client=_github(
                httpx.Response(200, json={"private": True, "permissions": {"push": False}})
            ),
        )
    with pytest.raises(ErreurDistant, match="expiré"):
        verifier_github(distant, "j", client=_github(httpx.Response(401)))
    with pytest.raises(ErreurDistant, match="Jeton GitHub manquant"):
        verifier_github(distant, None)
    info = verifier_github(
        distant,
        "j",
        client=_github(
            httpx.Response(
                200, json={"private": True, "permissions": {"push": True}, "full_name": "moi/etat"}
            )
        ),
    )
    assert info is not None and info.nom_complet == "moi/etat"


def test_client_lfs_http_api_batch() -> None:
    stock: dict[str, bytes] = {}
    vues: list[tuple[str, str, Any]] = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        vues.append((requete.method, requete.url.path, requete.headers.get("authorization")))
        if requete.url.path.endswith("/objects/batch"):
            corps = json.loads(requete.content)
            objets = []
            for o in corps["objects"]:
                if corps["operation"] == "upload" and o["oid"] not in stock:
                    actions = {
                        "upload": {"href": f"https://lfs.test/o/{o['oid']}"},
                        "verify": {"href": "https://lfs.test/verify"},
                    }
                elif corps["operation"] == "download":
                    actions = {"download": {"href": f"https://lfs.test/o/{o['oid']}"}}
                else:
                    actions = {}
                objets.append({**o, "actions": actions} if actions else o)
            return httpx.Response(200, json={"objects": objets})
        if requete.method == "PUT":
            stock[requete.url.path.rsplit("/", 1)[1]] = requete.content
            return httpx.Response(200)
        if requete.url.path == "/verify":
            return httpx.Response(200)
        return httpx.Response(200, content=stock[requete.url.path.rsplit("/", 1)[1]])

    client = ClientLFSHttp(
        "https://github.com/a/b.git/info/lfs",
        None,
        "jeton",
        client=httpx.Client(transport=httpx.MockTransport(repondre)),
    )
    assert client.absents({"a" * 64: 3}) == {"a" * 64}
    client.envoyer("a" * 64, 3, b"abc")
    assert client.absents({"a" * 64: 3}) == set()
    assert client.telecharger("a" * 64, 3) == b"abc"
    assert vues[0][2] is not None and vues[0][2].startswith("Basic ")

    # Un seul appel /objects/batch pour 5 objets envoyés et 1 seul pour 5 téléchargés.
    vues.clear()
    lot = {f"{i:064x}": 3 for i in range(1, 6)}
    assert client.absents(lot) == set(lot)
    for oid in sorted(lot):
        client.envoyer(oid, 3, b"xyz")
    batch_upload = [v for v in vues if v[1].endswith("/objects/batch")]
    assert len(batch_upload) == 1

    vues.clear()
    client.preparer_telechargements(lot)
    for oid in sorted(lot):
        assert client.telecharger(oid, 3) == b"xyz"
    batch_download = [v for v in vues if v[1].endswith("/objects/batch")]
    assert len(batch_download) == 1


def test_client_lfs_dossier(tmp_path: Path) -> None:
    Repo.init_bare(str(tmp_path / "nu"), mkdir=True)
    client = ClientLFSDossier(tmp_path / "nu")
    assert client.absents({"b" * 64: 1}) == {"b" * 64}
    client.envoyer("b" * 64, 1, b"x")
    assert client.telecharger("b" * 64, 1) == b"x"
    assert (tmp_path / "nu" / "lfs" / "objects" / "bb" / "bb" / ("b" * 64)).is_file()


# --- réglages ----------------------------------------------------------------------------------


def test_ef_ver_07_relier_depuis_les_reglages(
    installation: PointsSauvegarde, tmp_path: Path
) -> None:
    racine = installation.dossier.racine
    coffre = CoffreCompose([CoffreFichier(racine / "coffre.json")])
    config = ConfigDepotEtat()
    liaison = relier(
        racine, config, coffre, url=str(tmp_path / "nas"), jeton=None,
        frequence=FrequenceSynchro.APRES_POINT, chiffrement=True,
    )  # fmt: skip
    assert liaison.phrase is not None
    assert coffre.lire("cle_chiffrement_etat") is not None
    reglages = ReglagesDistant.charger(racine, config)
    assert (
        reglages.url == str(tmp_path / "nas") and reglages.frequence is FrequenceSynchro.APRES_POINT
    )
    # La clé existe déjà : pas de nouvelle phrase à la liaison suivante.
    again = relier(
        racine, config, coffre, url=str(tmp_path / "nas"), jeton=None,
        frequence=FrequenceSynchro.QUOTIDIENNE, chiffrement=True,
    )  # fmt: skip
    assert again.phrase is None

    synchro = synchronisation(racine, installation.chemin_depot, config, coffre)
    assert synchro is not None and synchro.chiffreur is not None
    synchro.pousser()
    etat = resume(racine, installation.chemin_depot, config, coffre)
    assert etat["relie"] and etat["chiffrement"] and etat["derniere"] and not etat["jeton_present"]
    assert '"url"' in (racine / "distant.json").read_text(encoding="utf-8")
    assert "cle" not in (racine / "distant.json").read_text(encoding="utf-8")


def test_frequence_d_envoi() -> None:
    reglages = ReglagesDistant("/nas", FrequenceSynchro.HORAIRE, True, "j", "c")
    assert envoi_du(reglages, EtatSynchro(), "abc")
    recent = EtatSynchro(distant="/nas", derniere="2999-01-01T00:00:00+00:00", tete_envoyee="x")
    assert not envoi_du(reglages, recent, "abc")
    assert not envoi_du(reglages, EtatSynchro(distant="/nas", tete_envoyee="abc"), "abc")
    manuel = ReglagesDistant("/nas", FrequenceSynchro.MANUELLE, True, "j", "c")
    assert not envoi_du(manuel, EtatSynchro(), "abc")
    apres = ReglagesDistant("/nas", FrequenceSynchro.APRES_POINT, True, "j", "c")
    assert envoi_du(apres, recent, "abc")
