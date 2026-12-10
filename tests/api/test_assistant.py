"""Assistant de premier lancement (EF-INS-03 à 06, EF-INS-09, EF-THM-11, ET-PLT-06, ADR 0043)."""

from __future__ import annotations

import shutil
import zipfile
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.acces_distant import AccesDistant, CodeInvalide, hotes_de_la_machine
from estran.api.authentification import GardienAcces
from estran.core.config import ConfigDepotEtat, ProfilMateriel, charger_config
from estran.core.registre_modeles import charger_config_modeles, charger_registre
from estran.modules.assistant import Assistant, affectations
from estran.modules.assistant.machine import Gpu, Machine, proposer
from estran.modules.assistant.yaml_edition import modifier_yaml
from estran.modules.coffre import CoffreCompose, CoffreFichier, definir_coffre
from estran.modules.rag.sources import charger as charger_sources
from estran.modules.superviseur.gestion import GestionAgents
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import IdentiteMachine, PointsSauvegarde
from estran.persistance.sauvegarde.migration_machine import exporter_archive

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
CONFIG_DEPOT = Path(__file__).resolve().parents[2] / "config"
MACHINE_ICI = IdentiteMachine("01MACHINEICI0000000000000A", "ici", "linux")
MOT_DE_PASSE = "plage-de-galets-2026"
CLE_VALIDE = "sk-ant-valide-0123456789"
JETON_TELEGRAM = "123456789:AAH" + "x" * 32


def faux_services(requete: httpx.Request) -> httpx.Response:
    """Anthropic, Google, Telegram et un serveur Ollama simulés."""
    hote, chemin = requete.url.host, requete.url.path
    if hote == "api.anthropic.com":
        ok = requete.headers.get("x-api-key") == CLE_VALIDE
        return httpx.Response(200 if ok else 401, json={"data": []})
    if hote == "generativelanguage.googleapis.com":
        return httpx.Response(429, json={})
    if hote == "api.telegram.org":
        if JETON_TELEGRAM not in chemin:
            return httpx.Response(401, json={"ok": False})
        if chemin.endswith("/getMe"):
            return httpx.Response(200, json={"ok": True, "result": {"username": "estran_bot"}})
        return httpx.Response(200, json={"ok": True, "result": [
            {"message": {"from": {"id": 4242, "first_name": "Guillaume", "is_bot": False}}},
            {"message": {"from": {"id": 7, "first_name": "Robot", "is_bot": True}}},
        ]})  # fmt: skip
    if hote == "ollama.local" and chemin == "/v1/models":
        return httpx.Response(200, json={"data": [{"id": "qwen3:8b"}]})
    raise httpx.ConnectError("injoignable", request=requete)


@pytest.fixture
def installation(tmp_path: Path) -> Iterator[tuple[Assistant, ContexteApi, Path]]:
    """Installation neuve : config par défaut du dépôt copiée, aucun agent, aucun mot de passe."""
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [])
    config = tmp_path / "config"
    shutil.copytree(CONFIG_DEPOT, config)
    definir_coffre(CoffreCompose([CoffreFichier(dossier.racine / "coffre.json")]))

    def points() -> PointsSauvegarde:
        return PointsSauvegarde(
            dossier, dossier.racine / "etat-estran", dossier_config=config, machine=MACHINE_ICI
        )

    assistant = Assistant(
        dossier.racine,
        config,
        gestion=lambda: GestionAgents(dossier, config / "agents.yaml"),
        points=points,
        transport=httpx.MockTransport(faux_services),
        detecteur=lambda: MACHINE_PC,
    )
    contexte = ContexteApi(
        dossier,
        config / "interface.yaml",
        points=points,
        acces=GardienAcces(dossier.racine),
        depot_etat=ConfigDepotEtat(),
        assistant=assistant,
    )
    yield assistant, contexte, config
    contexte.fermer()
    definir_coffre(None)


MACHINE_PC = Machine(
    systeme="linux", systeme_libelle="Linux", version_systeme="6.8", architecture="x86_64",
    processeur="Processeur de test", coeurs_physiques=4, coeurs_logiques=8, ram_go=16.0,
    gpus=(), adresses=("192.168.1.20",), ecran=True, nom_hote="poste",
)  # fmt: skip


# --- édition YAML -------------------------------------------------------------------------------


def test_edition_yaml_garde_les_commentaires() -> None:
    texte = (CONFIG_DEPOT / "estran.yaml").read_text(encoding="utf-8")
    modifie = modifier_yaml(
        texte,
        [
            (("profil_materiel",), "raspberrypi"),
            (("canaux", "telegram", "actif"), True),
            (("canaux", "telegram", "utilisateurs_autorises"), [4242]),
        ],
    )
    avant, apres = texte.splitlines(), modifie.splitlines()
    differentes = [(a, b) for a, b in zip(avant, apres, strict=True) if a != b]
    assert len(differentes) == 3
    assert any("identifiants numériques Telegram" in b for _, b in differentes)
    config = yaml.safe_load(modifie)
    assert config["canaux"]["telegram"]["utilisateurs_autorises"] == [4242]


def test_edition_yaml_element_de_liste_cle_absente_et_bloc() -> None:
    texte = "modeles:\n  - nom: a\n    url: x  # garde\n  - nom: b\n    url: y\n"
    modifie = modifier_yaml(texte, [(("modeles", "nom=b", "url"), "http://z")])
    assert "url: x  # garde" in modifie and "url: http://z" in modifie
    ajoute = modifier_yaml("api:\n  port: 1\n", [(("api", "hote"), "::1"), (("neuf", "a"), 2)])
    assert yaml.safe_load(ajoute) == {"api": {"port": 1, "hote": "::1"}, "neuf": {"a": 2}}
    bloc = modifier_yaml("a:  # note\n  - x\n  - y\nb: 1\n", [(("a",), ["z"])])
    assert bloc == "a: [z]  # note\nb: 1\n"


# --- affectations et machine --------------------------------------------------------------------


def test_affectations_avec_une_seule_cle() -> None:
    registre, _ = charger_registre(CONFIG_DEPOT / "modeles.yaml")
    anthropic = [m for m in registre.modeles if m.fournisseur.value == "anthropic"]
    niveaux, roles = affectations(anthropic)
    assert niveaux["expert"][0] == "claude-expert"
    assert niveaux["standard"][0] == "claude-standard"
    assert niveaux["leger"][0] == "claude-standard"
    assert roles["validation"] == "claude-standard" and roles["controle"] == "claude-expert"

    tous = list(registre.modeles)
    niveaux, roles = affectations(tous)
    assert niveaux["leger"][0] == "local-leger" and roles["curateur"] == "local-leger"


def test_ef_ins_05_profil_propose_et_limites() -> None:
    pi = proposer(MACHINE_PC.__class__(**{**MACHINE_PC.__dict__, "systeme": "raspberrypi",
                                          "ram_go": 4.0}))  # fmt: skip
    assert pi.profil is ProfilMateriel.RASPBERRYPI and pi.agents_conseilles == "1 ou 2"
    assert any("Modèle de langage local" in limite for limite in pi.limites)

    vps = proposer(MACHINE_PC.__class__(**{**MACHINE_PC.__dict__, "ecran": False}))
    assert vps.profil is ProfilMateriel.SERVEUR

    gpu = MACHINE_PC.__class__(
        **{**MACHINE_PC.__dict__, "systeme": "windows", "gpus": (Gpu("RTX", 12.0, "dediee"),)}
    )
    pc = proposer(gpu)
    assert pc.profil is ProfilMateriel.PC and pc.modele_local_possible
    assert not any("Modèle de langage local" in limite for limite in pc.limites)

    mac_intel = proposer(MACHINE_PC.__class__(**{**MACHINE_PC.__dict__, "systeme": "macos"}))
    assert any("Mac Intel" in limite for limite in mac_intel.limites)


# --- parcours complet par l'API -----------------------------------------------------------------


def test_ef_ins_03_parcours_complet_avec_une_seule_cle(
    installation: tuple[Assistant, ContexteApi, Path],
) -> None:
    assistant, contexte, config = installation
    client = TestClient(creer_application(contexte), base_url=BASE)

    etat = client.get("/api/assistant").json()
    assert not etat["termine"] and etat["courante"] == "accueil" and not etat["compte_configure"]

    # EF-THM-11 : réglages d'adaptation enregistrés avant tout mot de passe.
    interface = client.get("/api/interface").json()["config"]
    interface["reglages"]["taille_texte"] = 150
    interface["reglages"]["police"] = "dyslexie"
    assert client.put("/api/interface", json=interface, headers=ECRITURE).status_code == 200
    assert client.post("/api/assistant/langue", json={"langue": "fr"}, headers=ECRITURE).is_success
    assert client.put(
        "/api/assistant/etapes/accueil", json={"statut": "faite"}, headers=ECRITURE
    ).is_success
    # Le reste exige le compte.
    assert client.get("/api/assistant/machine").status_code == 401
    assert (
        client.put(
            "/api/assistant/etapes/compte", json={"statut": "passee"}, headers=ECRITURE
        ).status_code
        == 401
    )
    assert client.post(
        "/api/session/configurer", json={"mot_de_passe": MOT_DE_PASSE}, headers=ECRITURE
    ).is_success
    assert (
        client.put(
            "/api/assistant/etapes/compte", json={"statut": "passee"}, headers=ECRITURE
        ).status_code
        == 422
    )
    assert client.get("/api/assistant").json()["courante"] == "depart"
    # Après le mot de passe, l'apparence redevient protégée.
    assert (
        TestClient(creer_application(contexte), base_url=BASE).get("/api/interface").status_code
        == 401
    )

    client.put("/api/assistant/etapes/depart", json={"statut": "faite"}, headers=ECRITURE)
    machine = client.get("/api/assistant/machine").json()
    assert machine["proposition"]["profil"] == "pc" and machine["profil_actuel"] == "auto"
    assert client.put(
        "/api/assistant/profil", json={"profil": "serveur"}, headers=ECRITURE
    ).is_success
    assert charger_config(config / "estran.yaml").profil_materiel is ProfilMateriel.SERVEUR

    # EF-INS-06 : clé refusée avec marche à suivre, puis acceptée et rangée au coffre.
    refus = client.post("/api/assistant/modeles/cle", headers=ECRITURE,
                        json={"fournisseur": "anthropic", "cle": "sk-fausse"}).json()  # fmt: skip
    assert not refus["ok"] and "refuse" in refus["message"]
    assert any("console.anthropic.com" in etape for etape in refus["aide"])
    accord = client.post("/api/assistant/modeles/cle", headers=ECRITURE,
                         json={"fournisseur": "anthropic", "cle": CLE_VALIDE}).json()  # fmt: skip
    assert accord["ok"], accord
    modeles = client.get("/api/assistant/modeles").json()
    assert modeles["utilisables"] == ["claude-standard", "claude-expert"]
    anthropic = next(f for f in modeles["fournisseurs"] if f["id"] == "anthropic")
    assert anthropic["configure"] and "coffre.json" in modeles["coffre"]
    affectation = client.post("/api/assistant/modeles/affecter", headers=ECRITURE).json()
    assert affectation["niveaux"]["leger"] == ["claude-standard", "claude-expert"]
    roles = charger_config_modeles(config / "modeles.yaml", config / "roles.yaml")
    assert all(nom.startswith("claude-") for _, nom in roles.roles.references())
    assert "# Affectation des niveaux" in (config / "roles.yaml").read_text(encoding="utf-8")

    # Agent, Telegram, source.
    cree = client.post("/api/assistant/agents", headers=ECRITURE,
                       json={"nom": "principal", "titre": "Assistant"})  # fmt: skip
    assert cree.status_code == 201, cree.text
    assert client.get("/api/assistant/agents").json()["agents"] == ["principal"]
    mauvais = client.post("/api/assistant/telegram/verifier", headers=ECRITURE,
                          json={"jeton": "pas-un-jeton"}).json()  # fmt: skip
    assert not mauvais["ok"] and any("BotFather" in e for e in mauvais["aide"])
    bot = client.post("/api/assistant/telegram/verifier", headers=ECRITURE,
                      json={"jeton": JETON_TELEGRAM}).json()  # fmt: skip
    assert bot["ok"] and bot["details"]["bot"] == "estran_bot"
    personnes = client.post("/api/assistant/telegram/chercher", headers=ECRITURE).json()
    assert personnes["details"]["personnes"] == [{"id": 4242, "nom": "Guillaume", "pseudo": None}]
    assert client.put("/api/assistant/telegram", headers=ECRITURE,
                      json={"utilisateurs": [4242]}).is_success  # fmt: skip
    telegram = charger_config(config / "estran.yaml").canaux.telegram
    assert telegram.actif and telegram.utilisateurs_autorises == [4242]

    documents = config.parent / "documents"
    documents.mkdir()
    (documents / "note.md").write_text("# Note\nContenu.\n", encoding="utf-8")
    vide = client.post("/api/assistant/source/verifier", headers=ECRITURE,
                       json={"chemin": str(config.parent / "absent")}).json()  # fmt: skip
    assert not vide["ok"] and "n'existe pas" in vide["message"]
    verifie = client.post("/api/assistant/source/verifier", headers=ECRITURE,
                          json={"chemin": str(documents)}).json()  # fmt: skip
    assert verifie["ok"] and verifie["details"]["fichiers"] == 1
    assistant.lancer_indexation = lambda agent: None  # type: ignore[method-assign]
    ajout = client.post("/api/assistant/source", headers=ECRITURE,
                        json={"agent": "principal", "chemin": str(documents)})  # fmt: skip
    assert ajout.status_code == 201, ajout.text
    assert charger_sources(config).sources[0].cible == str(documents)

    for etape in ("machine", "modeles", "agent", "telegram"):
        client.put(f"/api/assistant/etapes/{etape}", json={"statut": "faite"}, headers=ECRITURE)
    fin = client.post("/api/assistant/terminer", headers=ECRITURE).json()
    assert fin["termine"] and fin["passees"] == ["source"]
    # EF-INS-04 : une étape passée se reprend plus tard.
    repris = client.post("/api/assistant/reprendre", headers=ECRITURE).json()
    assert not repris["termine"] and repris["courante"] is None


def test_ef_ins_06_serveur_local_et_cle_injoignable(
    installation: tuple[Assistant, ContexteApi, Path],
) -> None:
    import asyncio

    assistant, _, config = installation
    absent = asyncio.run(
        assistant.verifier_local("local-leger", "http://ollama.local/v1", "mistral")
    )
    assert not absent.ok and "ollama pull mistral" in absent.aide[0]
    present = asyncio.run(assistant.verifier_local("local-leger", "http://ollama.local/v1/", ""))
    assert present.ok
    registre, _ = charger_registre(config / "modeles.yaml")
    local = next(m for m in registre.modeles if m.nom == "local-leger")
    assert local.point_acces == "http://ollama.local/v1"
    assert [m.nom for m in assistant.utilisables()] == ["local-leger"]
    panne = asyncio.run(assistant.verifier_local("local-leger", "http://ailleurs:11434/v1", ""))
    assert not panne.ok and any("ollama serve" in c["resolution"] for c in panne.causes)
    google = asyncio.run(assistant.verifier_cle("google", "AIza-cle"))
    assert google.ok and "limite" in google.message


def test_installation_anterieure_consideree_terminee(tmp_path: Path) -> None:
    racine = tmp_path / "donnees"
    racine.mkdir()
    (racine / "acces.json").write_text("{}", encoding="utf-8")
    assert Assistant(racine, tmp_path / "config").termine


# --- installation sans écran (EF-INS-09, ET-PLT-06) ---------------------------------------------


def test_code_a_usage_unique() -> None:
    annonces: list[str] = []
    distant = AccesDistant(frozenset({"192.168.1.20"}), annoncer=annonces.append)
    premier = distant.code
    assert len(premier) == 9 and premier in annonces[0]
    with pytest.raises(CodeInvalide):
        distant.echanger("AAAA-AAAA")
    invitation = distant.echanger(premier.lower().replace("-", " "))
    assert distant.invitation_valide(invitation)
    assert distant.code != premier and len(annonces) == 2  # un nouveau code est affiché
    with pytest.raises(CodeInvalide):
        distant.echanger(premier)  # usage unique (compte comme un essai faux)
    for _ in range(3):
        with pytest.raises(CodeInvalide):
            distant.echanger("ZZZZ-ZZZZ")
    with pytest.raises(CodeInvalide) as remplace:
        distant.echanger("ZZZZ-ZZZZ")
    assert remplace.value.renouvele and len(annonces) == 3

    instant = [0.0]
    expire = AccesDistant(frozenset(), annoncer=annonces.append, horloge=lambda: instant[0],
                          duree_code_s=10)  # fmt: skip
    instant[0] = 11
    with pytest.raises(CodeInvalide, match="expiré"):
        expire.echanger(expire.code)


def test_ef_ins_09_assistant_depuis_un_autre_appareil(
    installation: tuple[Assistant, ContexteApi, Path],
) -> None:
    _, contexte, _ = installation
    annonces: list[str] = []
    contexte.distant = AccesDistant(hotes_de_la_machine(["192.168.1.20"]), annoncer=annonces.append)
    arrets: list[bool] = []
    contexte.apres_assistant = lambda: arrets.append(True)
    app = creer_application(contexte)
    telephone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.31", 50000))
    assert TestClient(app, base_url="http://pirate.example").get("/api/etat").status_code == 421

    etat = telephone.get("/api/assistant").json()
    assert etat["reseau"] and etat["invitation_requise"] and etat["etapes"] == []
    assert telephone.get("/api/interface").status_code == 401
    assert (
        telephone.post(
            "/api/session/configurer", json={"mot_de_passe": MOT_DE_PASSE}, headers=ECRITURE
        ).status_code
        == 401
    )
    assert telephone.post("/api/assistant/code", json={"code": "AAAA-AAAA"},
                          headers=ECRITURE).status_code == 403  # fmt: skip
    code = contexte.distant.code
    assert telephone.post("/api/assistant/code", json={"code": code}, headers=ECRITURE).is_success
    assert not telephone.get("/api/assistant").json()["invitation_requise"]
    assert telephone.get("/api/interface").status_code == 200
    assert telephone.post(
        "/api/session/configurer", json={"mot_de_passe": MOT_DE_PASSE}, headers=ECRITURE
    ).is_success
    assert telephone.get("/api/assistant/machine").status_code == 200

    # Sur la machine elle-même, pas de code (mais le mot de passe existe désormais).
    local = TestClient(app, base_url=BASE)
    assert not local.get("/api/assistant").json()["invitation_requise"]
    assert local.get("/api/assistant/machine").status_code == 401

    fin = telephone.post("/api/assistant/terminer", headers=ECRITURE).json()
    assert fin["termine"] and fin["reseau_ferme"]


# --- restauration (EF-MIG, depuis l'assistant) --------------------------------------------------


def test_restaurer_depuis_une_archive(
    installation: tuple[Assistant, ContexteApi, Path], tmp_path: Path
) -> None:
    assistant, _, config = installation
    ancienne = DossierDonnees(tmp_path / "ancienne")
    initialiser(ancienne, ["alpha"])
    config_ancienne = tmp_path / "config-ancienne"
    config_ancienne.mkdir()
    (config_ancienne / "estran.yaml").write_text(
        "version_format: 1\nprofil_materiel: raspberrypi\n", encoding="utf-8"
    )
    points = PointsSauvegarde(
        ancienne, ancienne.racine / "etat-estran", dossier_config=config_ancienne,
        machine=IdentiteMachine("01MACHINEAILLEURS000000000", "ailleurs", "windows"),
    )  # fmt: skip
    archive = exporter_archive(points, tmp_path / "export.zip")
    assert zipfile.is_zipfile(archive)

    # Une installation neuve a pu créer son dépôt d'état : il est mis de côté.
    assistant._points_service().creer("demarrage")  # type: ignore[attr-defined]
    assistant.lancer_indexation = lambda agent: None  # type: ignore[method-assign]
    recu = assistant.recuperer(str(archive), None, None)
    assert not recu["phrase_requise"] and recu["analyse"]["agents"] == ["alpha"]
    assert list((assistant.racine / "corbeille").iterdir())
    rapport = assistant.importer({}, {}, False)
    assert rapport["agents"] == ["alpha"]
    assert charger_config(config / "estran.yaml").profil_materiel is ProfilMateriel.RASPBERRYPI
    etat = assistant.etat(compte_configure=True)
    assert etat["restauree"] and etat["courante"] == "accueil"
    with pytest.raises(ValueError, match="déjà des agents"):
        assistant.recuperer(str(archive), None, None)
