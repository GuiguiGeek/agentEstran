"""Interpellation non bloquante du propriétaire (issue #138 volet 2, ADR 0092)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.boucle import FileMessagesProprietaire
from estran.core.interpellation import OUTIL_INTERPELLER
from estran.core.liaison import TypeMessage
from estran.interfaces.types import NatureDemande, ReponseApprobation, StatutBoucle

sys.path.insert(0, str(Path(__file__).parent))
from test_circuit import (
    AGENT,
    Banc,
    FauxModele,
    Horloge,
    appel,
    commande,
    finale,
    outils,
    run,
)

from estran.persistance import DossierDonnees, initialiser

E_COURS = "en_cours"


@pytest.fixture
def banc(tmp_path: Path) -> Iterator[Banc]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    b = Banc(dossier, Horloge())
    yield b
    for objet in b.ouverts:
        objet.fermer()


def interpeller(question: str = "Puis-je promettre la livraison au 20 ?") -> dict[str, Any]:
    return appel(
        OUTIL_INTERPELLER, question=question, categorie="echeance",
        contexte="Le client demande une date.",
    )  # fmt: skip


class Lire:
    """Outil de lecture ; pendant son exécution, le propriétaire répond par le centre."""

    def __init__(self, banc: Banc) -> None:
        self.banc = banc
        self.boucle: Any = None
        self.etats: list[str] = []

    def decrire(self) -> dict[str, Any]:
        return {"nom": "lire", "description": "lire", "categories": ["lecture"],
                "parametres": {"type": "object", "properties": {}}}  # fmt: skip

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        self.etats.append((await self.banc.kanban().lire(contexte["carte"])).etat.value)
        centre = self.banc.centre()
        (demande,) = await self.banc.approbations().en_attente()
        reponse = await centre.traiter(commande(f"/repondre {demande.id} Oui, le 20 convient."))
        assert "transmise" in reponse
        # Le travailleur dépose le message reçu du superviseur, adressé à la carte.
        _, type_, champs = self.banc.pilote.commandes[-1]
        assert type_ is TypeMessage.MESSAGE and champs["carte"] == contexte["carte"]
        self.boucle.messages.deposer(champs["texte"], champs["carte"])
        return "contenu lu"


def test_question_posee_sans_bloquer_puis_reponse_au_tour_suivant(banc: Banc) -> None:
    lire = Lire(banc)
    modele = FauxModele([
        outils(interpeller()),
        outils(appel("lire")),
        finale("Livraison promise au 20, comme convenu."),
    ])  # fmt: skip
    id_carte = banc.carte()
    boucle = banc.boucle(modele, [lire])
    lire.boucle = boucle

    resultat = run(boucle.executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert OUTIL_INTERPELLER in modele.outils_vus[0]
    assert "Question transmise" in str(modele.recus[1][-1].contenu)
    assert lire.etats == [E_COURS]  # la carte n'est jamais passée « en attente »
    dernier = str(modele.recus[2][-1].contenu)
    assert "<message_proprietaire>" in dernier and "Oui, le 20 convient." in dernier
    (demande,) = [d for d in run(_toutes(banc)) if d.carte == id_carte]
    assert demande.nature is NatureDemande.QUESTION
    assert demande.reponse is ReponseApprobation.REPONDUE
    assert demande.parametres == {"categorie": "echeance"}
    assert "Puis-je promettre" in banc.canal.envoyes[0] and "/repondre" in banc.canal.envoyes[0]
    assert run(banc.approbations().verifier_journal()) == []  # question et réponse tracées


async def _toutes(banc: Banc) -> list[Any]:
    import sqlite3

    with sqlite3.connect(banc.dossier.commun_db) as cnx:
        ids = [i for (i,) in cnx.execute("SELECT id FROM demande_approbation")]
    registre = banc.approbations()
    return [await registre.lire(i) for i in ids]


def test_question_sans_reponse_expire_et_previent_l_agent(banc: Banc) -> None:
    modele = FauxModele([outils(interpeller()), finale()])
    banc.carte()
    run(banc.boucle(modele).executer_une_carte())
    (demande,) = run(banc.approbations().en_attente())
    centre = banc.centre()
    assert "question" in run(centre.traiter(commande(f"/approuver {demande.id}")))
    banc.horloge.avancer(31 * 60)
    run(centre.echeances())
    _, type_, champs = banc.pilote.commandes[-1]
    assert type_ is TypeMessage.MESSAGE and "Pas de réponse" in champs["texte"]
    assert not any(t is TypeMessage.REPRENDRE for _, t, _ in banc.pilote.commandes)


def test_question_vide_refusee_et_idempotence(banc: Banc) -> None:
    modele = FauxModele([outils(appel(OUTIL_INTERPELLER, question="  ")), finale()])
    banc.carte()
    run(banc.boucle(modele).executer_une_carte())
    assert "Erreur" in str(modele.recus[1][-1].contenu)
    assert run(banc.approbations().en_attente()) == []


def test_messages_adresses_a_une_carte() -> None:
    file = FileMessagesProprietaire()
    file.deposer("pour tous")
    file.deposer("pour A", "A")
    file.deposer("pour B", "B")
    assert file.vider("A") == ["pour tous", "pour A"]
    assert file.vider("C") == []
    assert file.vider("B") == ["pour B"]


def test_delai_de_la_question(banc: Banc) -> None:
    banc.carte()
    run(banc.boucle(FauxModele([outils(interpeller()), finale()])).executer_une_carte())
    (demande,) = run(banc.approbations().en_attente())
    assert demande.expiration == banc.horloge() + timedelta(minutes=30)
