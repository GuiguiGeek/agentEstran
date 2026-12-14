"""Lot 5 : moteur d'alertes du superviseur (EF-ALR-01 à 03, ADR 0035)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.alertes import (
    ConfigAlertes,
    MoteurAlertes,
    PlageSilence,
    charger_alertes,
    en_silence,
)
from estran.core.controle import CentreControle
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.systeme import MesureMachine
from estran.interfaces.types import (
    DemandeApprobation,
    Evenement,
    GraviteAlerte,
    StatutEvenement,
)
from estran.modules.controle import RegistreAlertesSQLite
from estran.modules.superviseur.alertes import SondesSuperviseur, taux_erreurs
from estran.modules.telemetrie import PuitsSQLite
from estran.persistance import DossierDonnees, initialiser

RACINE = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


class Sondes:
    def __init__(self) -> None:
        self.agents: dict[str, dict[str, Any]] = {}
        self.erreurs: list[tuple[str, int, int]] = []
        self.mesure: MesureMachine | None = None
        self.demandes: list[DemandeApprobation] = []

    def etats_agents(self) -> Mapping[str, Mapping[str, Any]]:
        return self.agents

    def taux_erreurs(self, depuis: datetime) -> list[tuple[str, int, int]]:
        return self.erreurs

    def machine(self) -> MesureMachine | None:
        return self.mesure

    async def approbations_en_attente(self) -> list[DemandeApprobation]:
        return self.demandes


class Horloge:
    def __init__(self) -> None:
        self.instant = T0

    def __call__(self) -> datetime:
        return self.instant


@pytest.fixture
def registre(tmp_path: Path) -> Iterator[RegistreAlertesSQLite]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [])
    r = RegistreAlertesSQLite(dossier.commun_db)
    yield r
    r.fermer()


def _mesure(disque: float) -> MesureMachine:
    return MesureMachine(T0, 10, 40, 1000, 4000, disque, 3.5, 55.0)


def _evenement(
    nom: str, statut: StatutEvenement = StatutEvenement.OK, **attributs: Any
) -> Evenement:
    return Evenement(module="test", nom=nom, debut=T0, fin=T0, statut=statut, attributs=attributs)


def _moteur(
    registre: RegistreAlertesSQLite, sondes: Sondes, config: ConfigAlertes | None = None,
    envois: list[tuple[str, Sequence[str] | None]] | None = None, horloge: Horloge | None = None,
) -> MoteurAlertes:  # fmt: skip
    async def envoyer(texte: str, canaux: Sequence[str] | None) -> bool:
        if envois is not None:
            envois.append((texte, canaux))
        return True

    return MoteurAlertes(
        config or ConfigAlertes(), registre, sondes, envoyer=envoyer,
        horloge=horloge or Horloge(),
    )  # fmt: skip


def test_ef_alr_01_regles_par_defaut(registre: RegistreAlertesSQLite) -> None:
    """Les sept règles par défaut ouvrent chacune leur alerte."""
    sondes = Sondes()
    horloge = Horloge()
    sondes.agents = {
        "principal": {
            "etat": "redemarrage",
            "dernier_battement": (T0 - timedelta(minutes=5)).isoformat(),
        },
        "veille": {"etat": "inactif", "dernier_battement": T0.isoformat()},
        "arrete": {"etat": "arrete", "dernier_battement": "2020-01-01T00:00:00+00:00"},
        # Suspendu durablement (ADR 0036) : processus arrêté, pas d'alerte « muet ».
        "en-pause": {"etat": "suspendu", "pid": None,
                     "dernier_battement": "2020-01-01T00:00:00+00:00"},
    }  # fmt: skip
    sondes.erreurs = [("principal", 40, 20), ("veille", 5, 5)]
    sondes.mesure = _mesure(93.0)
    sondes.demandes = [
        DemandeApprobation(id="D1", agent="principal", carte="C1", boucle="B1", cle="k",
                           outil="ecrire_fichier", cree_le=T0 - timedelta(hours=1)),
        DemandeApprobation(id="D2", agent="principal", carte="C2", boucle="B2", cle="k",
                           cree_le=T0 - timedelta(minutes=2)),
    ]  # fmt: skip
    moteur = _moteur(registre, sondes, horloge=horloge)
    budget = {"portee": "global", "periode": "jour", "mesure": "cout", "fraction": 0.82}
    moteur.recevoir(_evenement("budget.alerte", agent="principal", **budget))
    coupure = {"agent": "principal", "carte": "C9", "motif": "Même appel répété."}
    moteur.recevoir(_evenement("boucle.coupe_circuit", StatutEvenement.ERREUR, **coupure))
    for _ in range(3):
        moteur.recevoir(_evenement("modeles.generer", StatutEvenement.ERREUR,
                                   **{"gen_ai.provider.name": "anthropic",
                                      "erreur.message": "503"}))  # fmt: skip
    moteur.recevoir(_evenement("autre.chose"))
    ouvertes = asyncio.run(moteur.verifier())
    par_regle = {a.regle: a for a in ouvertes}
    assert set(par_regle) == {
        "budget", "sans_progres", "fournisseur", "erreurs", "module_muet", "disque",
        "approbation",
    }  # fmt: skip
    assert len(ouvertes) == 7  # un seul agent muet, une seule approbation trop vieille
    assert par_regle["module_muet"].cle == "principal"
    assert par_regle["module_muet"].gravite is GraviteAlerte.CRITIQUE
    assert par_regle["erreurs"].cle == "principal"  # « veille » : trop peu de spans
    assert par_regle["approbation"].cle == "D1"
    assert "82 %" in par_regle["budget"].titre
    assert "anthropic" in par_regle["fournisseur"].titre


def test_alertes_a_etat_rafraichies_puis_resolues(registre: RegistreAlertesSQLite) -> None:
    sondes = Sondes()
    sondes.mesure = _mesure(95.0)
    horloge = Horloge()
    moteur = _moteur(registre, sondes, horloge=horloge)
    assert [a.regle for a in asyncio.run(moteur.verifier())] == ["disque"]
    horloge.instant += timedelta(minutes=1)
    assert asyncio.run(moteur.verifier()) == []  # même alerte, rafraîchie
    (active,) = asyncio.run(registre.actives())
    assert active.occurrences == 2
    sondes.mesure = _mesure(50.0)
    asyncio.run(moteur.verifier())
    assert asyncio.run(registre.actives()) == []
    (resolue,) = asyncio.run(registre.historique())
    assert resolue.resolue_le is not None


def test_point_de_sauvegarde_non_cree(registre: RegistreAlertesSQLite, tmp_path: Path) -> None:
    """ADR 0058 : un point bloqué (secret probable…) ouvre une alerte, résolue au point
    réussi suivant ; la sonde du superviseur lit le fichier écrit par ``PointsSauvegarde``."""
    fichier = tmp_path / "sauvegardes" / "dernier_echec.json"
    sondes = SondesSuperviseur(dict, tmp_path / "telemetrie.db", None, None, fichier)  # type: ignore[arg-type]
    envois: list[tuple[str, Sequence[str] | None]] = []
    moteur = _moteur(registre, sondes, envois=envois)  # type: ignore[arg-type]
    assert asyncio.run(moteur.verifier()) == []
    fichier.parent.mkdir()
    fichier.write_text(json.dumps({
        "declencheur": "fin_de_carte", "agent": "yann",
        "erreur": "Export bloqué : 8 secret(s) probable(s).", "detections": [],
    }), encoding="utf-8")  # fmt: skip
    (alerte,) = asyncio.run(moteur.verifier())
    assert (alerte.regle, alerte.agent) == ("sauvegarde", "yann")
    assert "fin de carte" in alerte.titre and "Export bloqué" in alerte.detail
    assert "Sauvegardes" in envois[0][0]
    fichier.unlink()
    asyncio.run(moteur.verifier())
    assert asyncio.run(registre.actives()) == []
    # Une sonde sans ``echec_sauvegarde`` (les autres processus) ne constate rien.
    assert asyncio.run(_moteur(registre, Sondes()).verifier()) == []


def test_fournisseur_resolu_par_un_succes(registre: RegistreAlertesSQLite) -> None:
    moteur = _moteur(registre, Sondes())
    for _ in range(3):
        moteur.recevoir(_evenement("modeles.generer", StatutEvenement.ERREUR,
                                   **{"gen_ai.provider.name": "ollama"}))  # fmt: skip
    asyncio.run(moteur.verifier())
    assert [a.regle for a in asyncio.run(registre.actives())] == ["fournisseur"]
    moteur.recevoir(_evenement("modeles.generer", **{"gen_ai.provider.name": "ollama"}))
    asyncio.run(moteur.verifier())
    assert asyncio.run(registre.actives()) == []


def test_ponctuelle_resolue_par_acquittement(registre: RegistreAlertesSQLite) -> None:
    moteur = _moteur(registre, Sondes())
    moteur.recevoir(_evenement("boucle.coupe_circuit", agent="a", carte="C1"))
    (alerte,) = asyncio.run(moteur.verifier())
    asyncio.run(moteur.verifier())
    assert len(asyncio.run(registre.actives())) == 1  # ne disparaît pas seule
    acquittee = asyncio.run(moteur.acquitter(alerte.id))
    assert acquittee.acquittee_le is not None and acquittee.resolue_le is not None
    with pytest.raises(KeyError):
        asyncio.run(moteur.acquitter("inconnue"))


def test_ef_alr_02_seuils_canaux_et_rappels(registre: RegistreAlertesSQLite) -> None:
    config = ConfigAlertes.model_validate({
        "regles": {
            "disque": {"seuil_pourcent": 50, "canaux": ["email"], "rappel_minutes": 30},
            "erreurs": {"actif": False},
            "budget": {"canaux": []},
        },
    })  # fmt: skip
    sondes = Sondes()
    sondes.mesure = _mesure(60.0)
    sondes.erreurs = [("principal", 100, 100)]
    envois: list[tuple[str, Sequence[str] | None]] = []
    horloge = Horloge()
    moteur = _moteur(registre, sondes, config, envois, horloge)
    moteur.recevoir(_evenement("budget.alerte", portee="global", fraction=0.9))
    ouvertes = asyncio.run(moteur.verifier())
    assert {a.regle for a in ouvertes} == {"disque", "budget"}  # erreurs : règle coupée
    assert len(envois) == 1  # budget : interface seulement
    texte, canaux = envois[0]
    assert canaux == ["email"] and texte.startswith("Alerte : Disque presque plein : 60 %")
    horloge.instant += timedelta(minutes=10)
    asyncio.run(moteur.verifier())
    assert len(envois) == 1  # rappel pas encore dû
    horloge.instant += timedelta(minutes=25)
    asyncio.run(moteur.verifier())
    assert len(envois) == 2 and "(rappel)" in envois[1][0]
    (disque,) = [a for a in asyncio.run(registre.actives()) if a.regle == "disque"]
    asyncio.run(moteur.acquitter(disque.id))
    horloge.instant += timedelta(hours=2)
    asyncio.run(moteur.verifier())
    assert len(envois) == 2  # acquittée : plus de rappel, mais toujours ouverte
    assert any(a.regle == "disque" for a in asyncio.run(registre.actives()))


def test_ef_alr_02_plages_de_silence(registre: RegistreAlertesSQLite) -> None:
    config = ConfigAlertes(
        fuseau="UTC", silence=[PlageSilence(debut="22:00", fin="07:00")],
    )  # fmt: skip
    assert en_silence(config, datetime(2026, 12, 9, 23, 30, tzinfo=UTC))
    assert en_silence(config, datetime(2026, 12, 10, 6, 59, tzinfo=UTC))
    assert not en_silence(config, datetime(2026, 12, 9, 12, 0, tzinfo=UTC))
    semaine = PlageSilence(debut="00:00", fin="23:59", jours=["sam", "dim"])
    assert semaine.contient(datetime(2026, 12, 12, 10, 0))  # samedi
    assert not semaine.contient(datetime(2026, 12, 9, 10, 0))  # mercredi
    sondes = Sondes()
    sondes.mesure = _mesure(92.0)
    envois: list[tuple[str, Sequence[str] | None]] = []
    horloge = Horloge()
    horloge.instant = datetime(2026, 12, 9, 23, 0, tzinfo=UTC)
    moteur = _moteur(registre, sondes, config, envois, horloge)
    asyncio.run(moteur.verifier())
    assert envois == []  # silence : l'avertissement attend
    sondes.agents = {"a": {"etat": "actif", "dernier_battement": "2026-12-09T20:00:00+00:00"}}
    asyncio.run(moteur.verifier())
    assert len(envois) == 1 and envois[0][0].startswith("Alerte critique")  # passe
    horloge.instant = datetime(2026, 12, 10, 7, 5, tzinfo=UTC)
    asyncio.run(moteur.verifier())
    assert len(envois) == 2 and "Disque" in envois[1][0]  # part à la fin du silence


def test_configuration_invalide_et_rechargement(
    tmp_path: Path, registre: RegistreAlertesSQLite
) -> None:
    fichier = tmp_path / "alertes.yaml"
    fichier.write_text("silence:\n  - debut: '25:00'\n    fin: '07:00'\n", encoding="utf-8")
    with pytest.raises(ErreurConfiguration, match="HH:MM"):
        charger_alertes(fichier)
    assert charger_alertes(tmp_path / "absent.yaml") == ConfigAlertes()
    nouvelles = [ConfigAlertes(actif=False)]

    def recharger() -> ConfigAlertes | None:
        return nouvelles.pop() if nouvelles else None

    sondes = Sondes()
    sondes.mesure = _mesure(99.0)
    moteur = MoteurAlertes(ConfigAlertes(), registre, sondes, recharger=recharger)
    assert asyncio.run(moteur.verifier()) == []  # coupé par le rechargement
    assert moteur.config.actif is False


def test_fichier_livre_valide() -> None:
    config = charger_alertes(RACINE / "config" / "alertes.yaml")
    assert config.regles.budget.canaux == []
    assert config.silence


class Canal:
    def __init__(self, nom: str, echoue: bool = False) -> None:
        self.nom = nom
        self.echoue = echoue
        self.recus: list[str] = []

    async def envoyer(self, texte: str) -> None:
        if self.echoue:
            raise ConnectionError("hors ligne")
        self.recus.append(texte)


def test_ef_alr_03_telegram_puis_email_en_secours() -> None:
    telegram, email = Canal("telegram", echoue=True), Canal("email")
    centre = CentreControle(
        pilote=None,
        agents=[],
        kanban=None,
        approbations=None,  # type: ignore[arg-type]
        canaux=[telegram, email],  # type: ignore[list-item]
    )
    assert asyncio.run(centre.alerter("disque plein"))
    assert email.recus == ["disque plein"]
    assert asyncio.run(centre.alerter("x", ["email"])) and email.recus[-1] == "x"
    assert not asyncio.run(centre.alerter("y", ["telegram"]))  # seul canal demandé en panne
    assert not asyncio.run(centre.alerter("z", []))
    combine = Canal("telegram+email")
    centre2 = CentreControle(
        pilote=None,
        agents=[],
        kanban=None,
        approbations=None,  # type: ignore[arg-type]
        canaux=[combine],  # type: ignore[list-item]
    )
    assert asyncio.run(centre2.alerter("w", ["email"])) and combine.recus == ["w"]


def test_taux_erreurs_depuis_les_agregats(tmp_path: Path) -> None:
    dossier = DossierDonnees(tmp_path / "d")
    initialiser(dossier, [])
    puits = PuitsSQLite(dossier.telemetrie_db, demarrer=False)
    debut = datetime.now(UTC)
    for i in range(10):
        puits.recevoir(Evenement(
            module="boucle", nom="boucle.tour", debut=debut, fin=debut,
            statut=StatutEvenement.ERREUR if i < 4 else StatutEvenement.OK,
            attributs={"agent": "principal"},
        ))  # fmt: skip
    puits.vider_maintenant()
    puits.fermer()
    lignes = taux_erreurs(dossier.telemetrie_db, debut - timedelta(minutes=5))
    assert lignes == [("principal", 10, 4)]
    assert taux_erreurs(dossier.telemetrie_db, debut + timedelta(minutes=5)) == []
    assert taux_erreurs(tmp_path / "absente.db", debut) == []


def test_cli_alertes_noms_regles_couvre_sauvegarde() -> None:
    from estran.cli_alertes import NOMS_REGLES

    assert "sauvegarde" in NOMS_REGLES
    assert set(type(ConfigAlertes().regles).model_fields) <= set(NOMS_REGLES)


def test_taux_erreurs_chemin_avec_diese(tmp_path: Path) -> None:
    dossier = DossierDonnees(tmp_path / "donnees #1")
    initialiser(dossier, [])
    debut = datetime.now(UTC)
    assert taux_erreurs(dossier.telemetrie_db, debut - timedelta(minutes=5)) == []
