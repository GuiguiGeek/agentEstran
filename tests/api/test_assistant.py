"""Assistant de premier lancement (EF-INS-03 à 06, EF-INS-09, EF-THM-11, ET-PLT-06, ADR 0043)."""

from __future__ import annotations

import json
import shutil
import time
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
from estran.modules.assistant.modeles_locaux import (
    OLLAMA_LOCAL,
    Recommandation,
    charger_catalogue,
    entree_registre,
    nom_registre,
    recommander,
)
from estran.modules.assistant.yaml_edition import ajouter_element, modifier_yaml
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
    if hote == "127.0.0.1" and requete.url.port == 11434:
        return ollama_local(requete)
    if hote == "ollama.local" and chemin == "/v1/models":
        return httpx.Response(200, json={"data": [{"id": "qwen3:8b"}]})
    raise httpx.ConnectError("injoignable", request=requete)


#: Modèles présents dans le faux Ollama local ; le téléchargement y ajoute le modèle demandé.
OLLAMA_INSTALLES: list[str] = []


def ollama_local(requete: httpx.Request) -> httpx.Response:
    chemin = requete.url.path
    if chemin == "/api/tags":
        return httpx.Response(200, json={"models": [{"name": n} for n in OLLAMA_INSTALLES]})
    if chemin == "/v1/models":
        return httpx.Response(200, json={"data": [{"id": n} for n in OLLAMA_INSTALLES]})
    if chemin == "/api/pull":
        demande = json.loads(requete.content)["model"]
        if demande == "inconnu:1b":
            return httpx.Response(
                200, text='{"error":"pull model manifest: file does not exist"}\n'
            )
        OLLAMA_INSTALLES.append(demande)
        lignes = [
            {"status": "pulling manifest"},
            {"status": "pulling abc", "completed": 50, "total": 100},
            {"status": "pulling abc", "completed": 100, "total": 100},
            {"status": "success"},
        ]
        return httpx.Response(200, text="".join(json.dumps(x) + "\n" for x in lignes))
    return httpx.Response(404)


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
    # Juste après le compte : l'emplacement des données (ADR 0077), avant d'y ranger quoi que ce
    # soit ; on garde celui proposé.
    assert client.get("/api/assistant").json()["courante"] == "donnees"
    client.put("/api/assistant/etapes/donnees", json={"statut": "faite"}, headers=ECRITURE)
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


# --- modèles locaux proposés selon la machine (ADR 0055) ----------------------------------------


def _machine(**valeurs: object) -> Machine:
    return Machine(**{**MACHINE_PC.__dict__, **valeurs})  # type: ignore[arg-type]


def test_modeles_locaux_conseilles_selon_la_machine() -> None:
    catalogue = charger_catalogue()
    assert catalogue and all(m.taille_go > 0 for m in catalogue)

    def conseille(machine: Machine) -> Recommandation:
        return next(r for r in recommander(machine, catalogue) if r.conseille)

    # PC Windows de 16 Go sans carte graphique : un modèle de 4 B environ, sur le processeur.
    windows = _machine(systeme="windows", ram_go=16.0)
    choix = conseille(windows)
    assert choix.materiel == "cpu" and choix.tient and choix.vitesse in {"rapide", "correcte"}
    assert 2 <= choix.modele.parametres <= 9
    assert not any(r.tient for r in recommander(windows, catalogue) if r.modele.memoire_go > 12)

    # Raspberry Pi de 4 Go : le plus petit, qui tient quand même.
    pi = conseille(_machine(systeme="raspberrypi", architecture="aarch64", ram_go=4.0))
    assert pi.plus_petit and pi.tient and pi.modele.parametres < 1

    # VPS de 2 Go : rien ne tient, le plus petit reste proposé avec un avertissement.
    vps = conseille(_machine(ram_go=2.0, ecran=False))
    assert vps.plus_petit and not vps.tient and "plus petit" in vps.raison

    # Carte graphique de 24 Go : un modèle bien plus capable, sur la carte.
    gpu = recommander(_machine(ram_go=32.0, gpus=(Gpu("RTX", 24.0, "dediee"),)), catalogue)
    assert next(r for r in gpu if r.conseille).modele.qualite > choix.modele.qualite
    assert all(r.materiel == "gpu" for r in gpu if r.modele.memoire_go <= 22)


def test_nom_registre_et_entree_valide(tmp_path: Path) -> None:
    modele = charger_catalogue()[0]
    assert nom_registre("qwen3.5:4b-q4_K_M") == "local-qwen3.5-4b-q4_k_m"
    fichier = tmp_path / "modeles.yaml"
    shutil.copy(CONFIG_DEPOT / "modeles.yaml", fichier)
    avant = fichier.read_text(encoding="utf-8")
    assert ajouter_element(fichier, ("modeles",), entree_registre(modele, OLLAMA_LOCAL))
    apres = fichier.read_text(encoding="utf-8")
    assert apres.startswith(avant.rstrip("\n")) and "# Registre des modèles" in apres
    # Deuxième ajout : mis à jour sur place, pas de doublon.
    assert not ajouter_element(
        fichier, ("modeles",), entree_registre(modele, "http://autre:11434/v1")
    )
    registre, _ = charger_registre(fichier)
    locaux = [m for m in registre.modeles if m.identifiant == modele.identifiant]
    assert len(locaux) == 1 and locaux[0].point_acces == "http://autre:11434/v1"
    assert locaux[0].prix.entree == 0 and locaux[0].fournisseur.value == "compatible-openai"


def test_modeles_locaux_par_l_api_telechargement_et_registre(
    installation: tuple[Assistant, ContexteApi, Path],
) -> None:
    _, contexte, config = installation
    OLLAMA_INSTALLES[:] = ["qwen3.5:0.8b-q8_0"]
    with TestClient(creer_application(contexte), base_url=BASE) as client:
        client.post("/api/session/configurer", json={"mot_de_passe": MOT_DE_PASSE},
                    headers=ECRITURE)  # fmt: skip
        reponse = client.get("/api/assistant/modeles/locaux")
        assert reponse.status_code == 200, reponse.text
        donnees = reponse.json()
        assert [s["nom"] for s in donnees["serveurs"]] == ["Ollama"]
        assert donnees["point_acces"] == OLLAMA_LOCAL
        assert "ollama.com/download" in donnees["installation"]["lien"]
        modeles = {m["identifiant"]: m for m in donnees["modeles"]}
        assert modeles["qwen3.5:0.8b-q8_0"]["installe"]
        assert sum(m["conseille"] for m in donnees["modeles"]) == 1
        conseille = next(m for m in donnees["modeles"] if m["conseille"])
        assert conseille["commande"] == f"ollama pull {conseille['identifiant']}"

        # Déjà présent dans Ollama : inscrit au registre et utilisable tout de suite.
        ajout = client.post("/api/assistant/modeles/locaux", headers=ECRITURE,
                            json={"identifiant": "qwen3.5:0.8b-q8_0"}).json()  # fmt: skip
        assert ajout["ok"], ajout
        assert (
            "local-qwen3.5-0.8b-q8_0" in client.get("/api/assistant/modeles").json()["utilisables"]
        )

        # Absent : téléchargé par Ollama en tâche de fond, puis inscrit.
        cible = "qwen3.5:2b-q4_K_M"
        etat = client.post("/api/assistant/modeles/locaux/telecharger", headers=ECRITURE,
                           json={"identifiant": cible}).json()  # fmt: skip
        assert etat["etat"] in {"en_cours", "fini"}
        for _ in range(50):
            suivi = next(
                m
                for m in client.get("/api/assistant/modeles/locaux").json()["modeles"]
                if m["identifiant"] == cible
            )
            if suivi["telechargement"]["etat"] != "en_cours":
                break
            time.sleep(0.05)
        assert suivi["telechargement"]["etat"] == "fini", suivi
        assert suivi["installe"] and suivi["utilisable"] and suivi["dans_registre"]

        refus = client.post("/api/assistant/modeles/locaux", headers=ECRITURE,
                            json={"identifiant": "inconnu:1b"})  # fmt: skip
        assert refus.status_code == 422
    registre, _ = charger_registre(config / "modeles.yaml")
    assert {"local-qwen3.5-0.8b-q8_0", "local-qwen3.5-2b-q4_k_m"} <= {
        m.nom for m in registre.modeles
    }


def test_recuperer_phrase_requise_conserve_ancien_depot(
    installation: tuple[Assistant, ContexteApi, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from estran.persistance.sauvegarde import migration_machine
    from estran.persistance.sauvegarde.distant import PhraseRequise

    assistant, _, _ = installation
    points = assistant._points_service()  # type: ignore[attr-defined]
    points.creer("demarrage")
    destination = points.chemin_depot
    temoin = destination / "temoin.txt"
    temoin.write_text("existant", encoding="utf-8")

    def faux_recuperer(
        source: str, cible: Path, *, jeton: str | None = None, chiffreur: object = None
    ) -> object:
        cible.mkdir(parents=True, exist_ok=True)
        (cible / "partiel.txt").write_text("incomplet", encoding="utf-8")
        raise PhraseRequise("Phrase requise")

    monkeypatch.setattr(migration_machine, "recuperer", faux_recuperer)
    resultat = assistant.recuperer("https://exemple/depot.git", None, None)
    assert resultat == {"phrase_requise": True}
    assert temoin.is_file() and temoin.read_text(encoding="utf-8") == "existant"
    assert not (assistant.racine / "corbeille").exists()
    assert not destination.with_name(destination.name + ".tmp-import").exists()


def test_machine_detection_gpu_amd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from estran.modules.assistant import machine

    # 1. Linux via rocm-smi JSON
    rocm_json = json.dumps(
        {
            "card0": {
                "Card Series": "AMD Radeon RX 7900 XTX",
                "VRAM Total Memory (B)": str(24 * machine.GO),
            }
        }
    )
    monkeypatch.setattr(
        machine,
        "_commande",
        lambda args, delai=3.0: rocm_json if args[0] == "rocm-smi" else None,
    )
    gpus_rocm = machine._gpus("linux", "AMD Ryzen", 32.0)
    assert len(gpus_rocm) == 1
    assert gpus_rocm[0].nom == "AMD Radeon RX 7900 XTX"
    assert gpus_rocm[0].memoire_go == 24.0 and gpus_rocm[0].type == "dediee"

    # 2. Linux fallback /sys/class/drm (ignore < 2 Go et non-AMD)
    drm = tmp_path / "drm"
    (drm / "card0" / "device").mkdir(parents=True)
    (drm / "card0" / "device" / "vendor").write_text("0x1002\n", encoding="utf-8")
    (drm / "card0" / "device" / "product_name").write_text("Radeon RX 7800 XT\n", encoding="utf-8")
    (drm / "card0" / "device" / "mem_info_vram_total").write_text(
        str(16 * machine.GO), encoding="utf-8"
    )
    (drm / "card1" / "device").mkdir(parents=True)
    (drm / "card1" / "device" / "vendor").write_text("0x1002\n", encoding="utf-8")
    (drm / "card1" / "device" / "mem_info_vram_total").write_text(
        str(512 * 1024**2), encoding="utf-8"
    )
    monkeypatch.setattr(machine, "_commande", lambda args, delai=3.0: None)
    gpus_drm = machine._gpus_amd_linux(drm)
    assert [(g.nom, g.memoire_go) for g in gpus_drm] == [("Radeon RX 7800 XT", 16.0)]

    # 3. Windows via PowerShell Get-CimInstance (exclut virtuels et iGPU faibles)
    cim_json = json.dumps(
        [
            {
                "Name": "Microsoft Basic Display Adapter",
                "AdapterRAM": 4 * machine.GO,
                "AdapterCompatibility": "Microsoft",
            },
            {
                "Name": "AMD Radeon(TM) Graphics",
                "AdapterRAM": 512 * 1024**2,
                "AdapterCompatibility": "Advanced Micro Devices, Inc.",
            },
            {
                "Name": "AMD Radeon RX 6800 XT",
                "AdapterRAM": 4293918720,
                "AdapterCompatibility": "Advanced Micro Devices, Inc.",
            },
        ]
    )
    monkeypatch.setattr(
        machine,
        "_commande",
        lambda args, delai=3.0: cim_json if args[0] == "powershell" else None,
    )
    gpus_win = machine._gpus("windows", "AMD Ryzen", 32.0)
    assert len(gpus_win) == 1
    assert gpus_win[0].nom == "AMD Radeon RX 6800 XT"
    assert gpus_win[0].type == "dediee"
