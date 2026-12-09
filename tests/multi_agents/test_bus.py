"""Bus de messages sur commun.db : forum, canaux directs, annuaire (lot 6, ADR 0027)."""

import asyncio
import sqlite3
from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.chargeur import verifier_compatibilite
from estran.core.multi_agents import (
    Abonnements,
    ConfigAgents,
    LimitesBus,
    ProfilAgent,
    Salon,
    allers_retours,
    charger_agents,
)
from estran.interfaces import CONTRATS, BusMessages
from estran.interfaces.erreurs import (
    ErreurConfiguration,
    ErreurPermanente,
    ErreurQuota,
    ErreurSecurite,
)
from estran.interfaces.types import (
    AUTEUR_PROPRIETAIRE,
    EspaceMessage,
    MessageBus,
    TypeMessageBus,
)
from estran.modules.bus import BusSQLite, synchroniser_annuaire
from estran.persistance import DossierDonnees, initialiser

T0 = datetime(2026, 12, 8, 22, 0, tzinfo=UTC)
AGENTS = ["alpha", "beta", "gamma"]


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class Horloge:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> datetime:
        return self.t


def config(**limites: Any) -> ConfigAgents:
    return ConfigAgents(
        salons=[Salon(nom="general"), Salon(nom="code"), Salon(nom="veille")],
        limites=LimitesBus(intervalle_releve_s=0.01, **limites),
        agents={
            "alpha": ProfilAgent(role="developpeur", competences=["python", "tests"]),
            "beta": ProfilAgent(
                role="veilleur", description="Lit le web",
                abonnements=Abonnements(salons=["veille"], mots_cles=["Sécurité"]),
            ),
            "gamma": ProfilAgent(accepte_delegations=False),
        },
    )  # fmt: skip


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, AGENTS)
    synchroniser_annuaire(d.commun_db, config(), AGENTS)
    return d


@pytest.fixture
def horloge() -> Horloge:
    return Horloge()


@pytest.fixture
def ouvrir(dossier: DossierDonnees, horloge: Horloge) -> Iterator[Any]:
    ouverts: list[BusSQLite] = []

    def fabrique(identite: str, conf: ConfigAgents | None = None) -> BusSQLite:
        bus = BusSQLite(dossier.commun_db, identite, conf or config(), horloge=horloge)
        ouverts.append(bus)
        return bus

    yield fabrique
    for bus in ouverts:
        bus.fermer()


async def tout(bus: BusSQLite, depuis: str | None = None) -> list[MessageBus]:
    return [m async for m in bus.relire(depuis)]


def forum(canal: str, contenu: str, **champs: Any) -> MessageBus:
    return MessageBus(canal=canal, contenu=contenu, **champs)


# --- Contrat et configuration -------------------------------------------------------------


def test_bus_respecte_son_contrat(ouvrir: Any) -> None:
    bus = ouvrir("alpha")
    assert isinstance(bus, BusMessages)
    verifier_compatibilite(CONTRATS["BusMessages"], BusSQLite)


def test_config_absente_donne_un_salon_general(tmp_path: Path) -> None:
    conf = charger_agents(tmp_path / "absent.yaml")
    assert [s.nom for s in conf.salons] == ["general"]
    assert conf.profil("inconnu").abonnements.salons == ["general"]


def test_config_refuse_un_abonnement_a_un_salon_inconnu(tmp_path: Path) -> None:
    fichier = tmp_path / "agents.yaml"
    fichier.write_text(
        "salons:\n  - nom: general\nagents:\n  alpha:\n    abonnements:\n"
        "      salons: [inexistant]\n",
        encoding="utf-8",
    )
    with pytest.raises(ErreurConfiguration, match="inexistant"):
        charger_agents(fichier)


def test_config_livree_est_valide() -> None:
    conf = charger_agents(Path(__file__).parents[2] / "config" / "agents.yaml")
    assert conf.salon_existe("general")


def test_allers_retours() -> None:
    assert allers_retours(["a", "b", "a", "b"], "a", "b") == 3
    assert allers_retours(["a", "c", "a", "b"], "a", "b") == 1
    assert allers_retours(["a", "a"], "a", "b") == 0


# --- Annuaire (EF-AGT-01, EF-AGT-06) --------------------------------------------------------


def test_ef_agt_06_annuaire_liste_roles_et_competences(ouvrir: Any) -> None:
    fiches = run(ouvrir("gamma").annuaire())
    par_nom = {f["nom"]: f for f in fiches}
    assert set(par_nom) == set(AGENTS)
    assert par_nom["alpha"]["role"] == "developpeur"
    assert par_nom["alpha"]["competences"] == ["python", "tests"]
    assert par_nom["gamma"]["accepte_delegations"] is False


def test_agent_retire_reste_inactif_dans_l_annuaire(dossier: DossierDonnees, ouvrir: Any) -> None:
    synchroniser_annuaire(dossier.commun_db, config(), ["alpha", "beta"])
    bus = ouvrir("alpha")
    assert {f["nom"] for f in run(bus.annuaire())} == {"alpha", "beta"}
    assert {f["nom"] for f in run(bus.annuaire(actifs=False))} == set(AGENTS)


# --- Forum (EF-FOR-01 à 04, EF-FOR-06) ---------------------------------------------------------


def test_et_bus_01_message_ecrit_avant_distribution_et_auteur_impose(
    dossier: DossierDonnees, ouvrir: Any
) -> None:
    alpha = ouvrir("alpha")
    publie = run(alpha.publier(forum("general", "Bonjour", auteur="proprietaire")))
    assert publie.auteur == "alpha"
    assert publie.fil == publie.id and publie.rang == 1
    with sqlite3.connect(dossier.commun_db) as c:
        assert c.execute("SELECT auteur, contenu FROM message").fetchall() == [("alpha", "Bonjour")]


def test_ef_for_02_types_de_messages() -> None:
    assert {t.value for t in TypeMessageBus} >= {
        "info", "question", "aide", "offre_tache", "alerte", "reponse"
    }  # fmt: skip


def test_ef_for_03_abonnements_filtres_par_le_bus(ouvrir: Any) -> None:
    alpha, beta, gamma = ouvrir("alpha"), ouvrir("beta"), ouvrir("gamma")
    run(alpha.publier(forum("general", "Pour tous")))
    run(alpha.publier(forum("code", "Revue de code")))
    run(alpha.publier(forum("code", "Faille trouvée", mots_cles=["#securite"])))
    run(alpha.publier(forum("veille", "Article")))
    assert [m.contenu for m in run(tout(beta))] == ["Faille trouvée", "Article"]
    assert [m.contenu for m in run(tout(gamma))] == ["Pour tous"]
    assert run(tout(alpha)) == []  # jamais ses propres messages
    run(gamma.abonner(["general", "code"]))
    assert [m.contenu for m in run(tout(gamma))] == ["Pour tous", "Revue de code", "Faille trouvée"]
    with pytest.raises(ErreurPermanente, match="Salon inconnu"):
        run(gamma.abonner(["nulle-part"]))


def test_destinataire_nomme_recoit_hors_abonnement(ouvrir: Any) -> None:
    alpha, beta = ouvrir("alpha"), ouvrir("beta")
    run(alpha.publier(forum("code", "Beta, tu peux regarder ?", destinataires=["beta"])))
    assert [m.contenu for m in run(tout(beta))] == ["Beta, tu peux regarder ?"]
    with pytest.raises(ErreurPermanente, match="Destinataire inconnu"):
        run(alpha.publier(forum("code", "?", destinataires=["delta"])))


def test_salon_et_fil_inconnus_refuses(ouvrir: Any) -> None:
    alpha = ouvrir("alpha")
    with pytest.raises(ErreurPermanente, match="Salon inconnu"):
        run(alpha.publier(forum("nulle-part", "x")))
    with pytest.raises(ErreurPermanente, match="Fil inconnu"):
        run(alpha.publier(forum("general", "x", fil="01JZZZZZZZZZZZZZZZZZZZZZZZ")))


def test_ef_for_04_quota_horaire(ouvrir: Any, horloge: Horloge) -> None:
    alpha = ouvrir("alpha", config(messages_par_heure=3))
    for i in range(3):
        run(alpha.publier(forum("general", f"m{i}")))
    with pytest.raises(ErreurQuota, match="Quota"):
        run(alpha.publier(forum("general", "de trop")))
    horloge.t += timedelta(hours=1, seconds=1)
    run(alpha.publier(forum("general", "nouvelle heure")))
    proprietaire = ouvrir(AUTEUR_PROPRIETAIRE, config(messages_par_heure=3))
    for i in range(5):  # le propriétaire n'a pas de quota
        run(proprietaire.publier(forum("general", f"p{i}")))


def test_taille_maximale(ouvrir: Any) -> None:
    alpha = ouvrir("alpha", config(taille_max=100))
    with pytest.raises(ErreurQuota, match="trop long"):
        run(alpha.publier(forum("general", "x" * 101)))
    with pytest.raises(ErreurPermanente, match="vide"):
        run(alpha.publier(forum("general", "   ")))


def test_ef_coo_03_ping_pong_coupe(ouvrir: Any, horloge: Horloge) -> None:
    conf = config(ping_pong_allers_retours=2, ping_pong_minutes=10)
    alpha, beta = ouvrir("alpha", conf), ouvrir("beta", conf)
    premier = run(alpha.publier(forum("general", "ping")))
    run(beta.publier(forum("general", "pong", fil=premier.id)))
    run(alpha.publier(forum("general", "ping", fil=premier.id)))
    run(beta.publier(forum("general", "pong", fil=premier.id)))
    run(alpha.publier(forum("general", "ping", fil=premier.id)))  # 2 allers-retours
    with pytest.raises(ErreurQuota, match="ping-pong"):
        run(beta.publier(forum("general", "pong", fil=premier.id)))
    horloge.t += timedelta(minutes=11)
    run(beta.publier(forum("general", "pong, plus tard", fil=premier.id)))


def test_ef_for_06_proprietaire_lit_ecrit_epingle_modere(ouvrir: Any) -> None:
    alpha, proprietaire, gamma = ouvrir("alpha"), ouvrir(AUTEUR_PROPRIETAIRE), ouvrir("gamma")
    m = run(alpha.publier(forum("general", "Message douteux")))
    run(proprietaire.publier(forum("general", "Consigne du propriétaire")))
    assert [x.contenu for x in run(tout(proprietaire))] == ["Message douteux"]
    epingle = run(proprietaire.epingler(m.id))
    assert epingle.epingle
    assert [x.id for x in run(proprietaire.lister(epingles=True))] == [m.id]
    modere = run(proprietaire.moderer(m.id, "Hors sujet"))
    assert modere.modere == "Hors sujet"
    assert [x.contenu for x in run(tout(gamma))] == ["Consigne du propriétaire"]
    assert [x.contenu for x in run(gamma.lister())] == ["Consigne du propriétaire"]
    assert len(run(proprietaire.lister(moderes=True))) == 2
    run(proprietaire.moderer(m.id, None))
    assert len(run(gamma.lister())) == 2
    with pytest.raises(ErreurSecurite):
        run(alpha.epingler(m.id))
    with pytest.raises(ErreurSecurite):
        run(alpha.moderer(m.id, "non"))


# --- Livraison (ET-BUS-01, ET-BUS-02) ---------------------------------------------------------


def test_et_bus_02_au_moins_une_fois_jusqu_a_l_accuse(ouvrir: Any) -> None:
    alpha, gamma = ouvrir("alpha"), ouvrir("gamma")
    ids = [run(alpha.publier(forum("general", f"m{i}"))).id for i in range(3)]
    assert [m.id for m in run(tout(gamma))] == ids
    assert [m.id for m in run(tout(gamma))] == ids  # rien d'accusé : tout revient
    run(gamma.accuser(ids[1]))
    assert [m.id for m in run(tout(gamma))] == ids[2:]
    run(gamma.accuser(ids[0]))  # un accusé plus ancien ne recule pas
    assert [m.id for m in run(tout(gamma))] == ids[2:]
    assert [m.id for m in run(tout(gamma, depuis=ids[0]))] == ids[1:]
    gamma_relance = ouvrir("gamma")  # reconnexion : repart du dernier accusé
    assert [m.id for m in run(tout(gamma_relance))] == ids[2:]


def test_recevoir_attend_les_nouveaux_messages(ouvrir: Any) -> None:
    alpha, gamma = ouvrir("alpha"), ouvrir("gamma")

    async def scenario() -> list[str]:
        recus: list[str] = []

        async def ecouter() -> None:
            async for m in gamma.recevoir():
                recus.append(m.contenu)
                if len(recus) == 2:
                    return

        tache = asyncio.create_task(ecouter())
        await alpha.publier(forum("general", "un"))
        await asyncio.sleep(0.05)
        await alpha.publier(forum("general", "deux"))
        await asyncio.wait_for(tache, 5)
        return recus

    assert run(scenario()) == ["un", "deux"]


# --- Canaux directs (EF-DIR-01, 02, 05) --------------------------------------------------------


def test_ef_dir_01_canal_prive_a_plusieurs(ouvrir: Any) -> None:
    alpha, beta, gamma = ouvrir("alpha"), ouvrir("beta"), ouvrir("gamma")
    canal = run(alpha.ouvrir_canal(["beta", "gamma"], "Projet X"))
    assert canal["membres"] == ["alpha", "beta", "gamma"]
    assert run(beta.ouvrir_canal(["alpha", "gamma"]))["id"] == canal["id"]
    run(alpha.publier(MessageBus(espace=EspaceMessage.DIRECT, canal=canal["id"], contenu="Salut")))
    assert [m.contenu for m in run(tout(beta))] == ["Salut"]
    assert [m.contenu for m in run(tout(gamma))] == ["Salut"]
    with pytest.raises(ErreurPermanente, match="au moins deux"):
        run(alpha.ouvrir_canal([]))
    with pytest.raises(ErreurPermanente, match="Agent inconnu"):
        run(alpha.ouvrir_canal(["delta"]))


def test_canal_direct_prive(ouvrir: Any) -> None:
    alpha, gamma = ouvrir("alpha"), ouvrir("gamma")
    envoye = run(alpha.envoyer_direct(["beta"], "Secret"))
    assert envoye.destinataires == ["beta"]
    assert run(tout(gamma)) == []
    assert run(gamma.lire(envoye.id)) is None
    assert run(gamma.lister()) == []
    assert run(gamma.canaux()) == []
    with pytest.raises(ErreurSecurite, match="membres"):
        run(gamma.publier(MessageBus(espace=EspaceMessage.DIRECT, canal=envoye.canal, contenu="?")))


def test_ef_dir_05_proprietaire_lit_tous_les_canaux(ouvrir: Any) -> None:
    alpha, proprietaire = ouvrir("alpha"), ouvrir(AUTEUR_PROPRIETAIRE)
    envoye = run(alpha.envoyer_direct(["beta"], "Entre nous"))
    assert [c["id"] for c in run(proprietaire.canaux())] == [envoye.canal]
    assert [m.contenu for m in run(proprietaire.lister(espace=EspaceMessage.DIRECT))] == [
        "Entre nous"
    ]
    assert [m.contenu for m in run(tout(proprietaire))] == ["Entre nous"]


def test_ef_dir_02_requete_reponse_avec_delai(ouvrir: Any) -> None:
    alpha, beta = ouvrir("alpha"), ouvrir("beta")
    canal = run(alpha.ouvrir_canal(["beta"]))

    async def scenario() -> tuple[MessageBus | None, MessageBus | None]:
        async def repondre() -> None:
            async for m in beta.recevoir():
                if m.type is TypeMessageBus.REQUETE:
                    await beta.repondre(m, "42")
                    await beta.accuser(m.id)
                    return

        tache = asyncio.create_task(repondre())
        reponse = await alpha.requete(
            MessageBus(espace=EspaceMessage.DIRECT, canal=canal["id"], contenu="La réponse ?"),
            delai_s=5,
        )
        await tache
        sans_reponse = await alpha.requete(
            MessageBus(espace=EspaceMessage.DIRECT, canal=canal["id"], contenu="Encore ?"),
            delai_s=0.05,
        )
        return reponse, sans_reponse

    reponse, sans_reponse = run(scenario())
    assert reponse is not None and reponse.contenu == "42" and reponse.auteur == "beta"
    assert reponse.correlation is not None and reponse.fil == reponse.correlation
    assert sans_reponse is None


def test_reponse_au_forum_revient_au_demandeur(ouvrir: Any) -> None:
    alpha, beta = ouvrir("alpha"), ouvrir("beta")
    question = run(beta.publier(forum("veille", "Qui sait ?", type=TypeMessageBus.QUESTION)))
    run(alpha.repondre(question, "Moi"))
    recus = run(tout(beta))
    assert [m.contenu for m in recus] == ["Moi"]
    assert recus[0].fil == question.id and recus[0].correlation == question.id
