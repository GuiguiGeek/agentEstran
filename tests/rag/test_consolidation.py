"""RAG, lot 7 : e-mail IMAP (EF-RAG-02), surveillance (EF-RAG-03), citations (EF-RAG-09),
retrait d'une source (EF-RAG-10), changement de modèle d'embedding (EF-RAG-13)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest
from test_pipeline import FauxEmbedder, corpus, ecrire, moteur

from estran.interfaces import ErreurConfiguration
from estran.modules.rag.connecteurs import ConnecteurDossier
from estran.modules.rag.connecteurs_email import (
    ConnecteurEmail,
    analyser_adresse,
    courriel_vers_markdown,
)
from estran.modules.rag.pipeline import MoteurRag
from estran.modules.rag.sources import Source, charger, inscrire, retirer
from estran.modules.rag.surveillance import SurveillanceSources

__all__ = ["corpus"]  # fixture importée

INSTANT = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)


def courriel(objet: str, texte: str, html: str | None = None, piece: bool = False) -> bytes:
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = objet, "Anne <anne@exemple.fr>", "moi@exemple.fr"
    m["Date"] = "Wed, 09 Dec 2026 10:00:00 +0100"
    m.set_content(texte)
    if html:
        m.add_alternative(html, subtype="html")
    if piece:
        m.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="devis.pdf")
    return bytes(m)


class FauxServeurImap:
    """Serveur IMAP en mémoire, sans aucune commande d'écriture (STORE, COPY, EXPUNGE…)."""

    def __init__(self, boites: dict[str, dict[int, bytes]], validite: int = 7) -> None:
        self.boites = boites
        self.validite = validite
        self.commandes: list[str] = []
        self.connexions: list[tuple[str, int, str]] = []
        self._courante = ""

    def ouvrir(self, hote: str, port: int, chiffrement: str) -> FauxServeurImap:
        self.connexions.append((hote, port, chiffrement))
        return self

    def login(self, utilisateur: str, mot_de_passe: str) -> None:
        assert (utilisateur, mot_de_passe) == ("moi@exemple.fr", "secret")
        self.commandes.append("LOGIN")

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> tuple[str, list[Any]]:
        assert readonly, "une boîte doit être ouverte en lecture seule (EXAMINE)"
        self.commandes.append(f"EXAMINE {mailbox}")
        self._courante = mailbox.strip('"')
        return "OK", [str(len(self.boites[self._courante])).encode()]

    def response(self, code: str) -> tuple[str, list[Any]]:
        return code, [str(self.validite).encode()]

    def uid(self, command: str, *args: str) -> tuple[str, list[Any]]:
        self.commandes.append(f"UID {command} {' '.join(args)}")
        messages = self.boites[self._courante]
        if command == "SEARCH":
            return "OK", [" ".join(str(u) for u in sorted(messages)).encode()]
        assert command == "FETCH" and args[1] == "(BODY.PEEK[])", "lecture sans marquer lu"
        uid = int(args[0])
        if uid not in messages:
            return "OK", [None]
        return "OK", [(f"1 (UID {uid} BODY[] {{n}}".encode(), messages[uid]), b")"]

    def logout(self) -> None:
        self.commandes.append("LOGOUT")


def connecteur_email(serveur: FauxServeurImap, **options: Any) -> ConnecteurEmail:
    return ConnecteurEmail(
        "imaps://imap.exemple.fr", "moi@exemple.fr", lambda: "secret",
        ouvrir=serveur.ouvrir, horloge=lambda: INSTANT, **options,
    )  # fmt: skip


# --- E-mail (EF-RAG-02) -----------------------------------------------------------------------


def test_ef_rag_02_courriel_vers_markdown() -> None:
    texte = courriel_vers_markdown(
        courriel("Devis marées", "Bonjour,\nle devis est joint.", piece=True)
    )
    assert texte.startswith("# Devis marées\n")
    assert "- De : Anne <anne@exemple.fr>" in texte and "- Date : " in texte
    assert "le devis est joint." in texte
    assert "## Pièces jointes" in texte and "- devis.pdf" in texte
    html = courriel_vers_markdown(
        courriel("Seulement HTML", "", html="<h2>Ordre du jour</h2><p>Point 1</p>")
    )
    assert "Seulement HTML" in html


def test_ef_rag_02_adresses_imap() -> None:
    assert analyser_adresse("imaps://imap.exemple.fr") == ("imap.exemple.fr", 993, "tls")
    assert analyser_adresse("imap://h:1143") == ("h", 1143, "starttls")
    assert analyser_adresse("imap.exemple.fr")[2] == "tls"
    with pytest.raises(ErreurConfiguration):
        analyser_adresse("http://exemple.fr")
    with pytest.raises(ErreurConfiguration):
        connecteur_email(FauxServeurImap({}), boites=('IN"BOX',))


def test_ef_rag_02_imap_en_lecture_seule_indexe_puis_suit_les_suppressions(
    tmp_path: Path,
) -> None:
    serveur = FauxServeurImap({
        "INBOX": {11: courriel("Réunion Douarnenez", "La réunion des marées est jeudi."),
                  12: courriel("Facture", "Facture du mois de novembre.")},
        "Archives": {3: courriel("Ancien projet", "Le phare de Kerbel a été repeint.")},
    })  # fmt: skip
    m, _ = moteur(tmp_path)
    c = connecteur_email(serveur, boites=("INBOX", "Archives"))
    bilan = asyncio.run(m.indexer("courriel", c))
    assert bilan.documents == 3 and bilan.portions_nouvelles >= 3
    (trouve,) = asyncio.run(m.rechercher("phare Kerbel", 1))
    assert trouve.portion.chemin == "Archives/7-3.eml"
    assert trouve.portion.titres[0] == "Ancien projet"
    # Lecture seule : EXAMINE, SEARCH et FETCH BODY.PEEK uniquement.
    ecritures = ("STORE", "COPY", "MOVE", "APPEND", "EXPUNGE", "DELETE", "CREATE")
    assert not [x for x in serveur.commandes if any(e in x for e in ecritures)]
    assert {x.split()[0] for x in serveur.commandes} == {"LOGIN", "EXAMINE", "UID", "LOGOUT"}

    # Rien de neuf : aucune relecture. Un message supprimé sur le serveur sort de l'index.
    serveur.commandes.clear()
    assert asyncio.run(m.indexer("courriel", c)).documents == 0
    assert not [x for x in serveur.commandes if "FETCH" in x]
    del serveur.boites["INBOX"][12]
    bilan = asyncio.run(m.indexer("courriel", c))
    assert bilan.portions_supprimees >= 1
    assert all(
        r.portion.chemin != "INBOX/7-12.eml" for r in asyncio.run(m.rechercher("Facture", 5))
    )


def test_ef_rag_02_fenetre_en_jours_et_mot_de_passe_requis() -> None:
    serveur = FauxServeurImap({"INBOX": {1: courriel("x", "y")}})
    c = connecteur_email(serveur, jours=30)

    async def lister() -> list[str]:
        return [chemin async for chemin in c.lister()]

    assert asyncio.run(lister()) == ["INBOX/7-1.eml"]
    assert "UID SEARCH SINCE 10-Nov-2026" in serveur.commandes
    sans = ConnecteurEmail("imaps://h", "moi@exemple.fr", lambda: None, ouvrir=serveur.ouvrir)
    with pytest.raises(ErreurConfiguration, match="Mot de passe"):
        asyncio.run(sans.lire("INBOX/7-1.eml"))


def test_connecteur_email_reutilise_la_session_imap(tmp_path: Path) -> None:
    """5 messages dans la même boîte : 1 seul LOGIN, 1 seul EXAMINE et 1 seul LOGOUT."""
    boite = {i: courriel(f"Sujet {i}", f"Corps du message {i}") for i in range(1, 6)}
    serveur = FauxServeurImap({"INBOX": boite})
    c = connecteur_email(serveur)
    m = MoteurRag(tmp_path / "rag.db", FauxEmbedder())
    try:
        bilan = asyncio.run(m.indexer("courriel", c))
        assert bilan.documents == 5
        assert sum(x.startswith("LOGIN") for x in serveur.commandes) == 1
        assert sum(x.startswith("EXAMINE") for x in serveur.commandes) == 1
        assert sum(x == "LOGOUT" for x in serveur.commandes) == 1
    finally:
        m.base.fermer()


def test_ef_rag_02_source_email_declaree(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="utilisateur"):
        Source(agent="a", nom="m", type="email", cible="imaps://h")
    source = Source(agent="a", nom="m", type="email", cible="imaps://h",
                    utilisateur="moi@exemple.fr", secret="imap_moi")  # fmt: skip
    inscrire(tmp_path, source)
    assert charger(tmp_path).sources[0].intervalle == 60


# --- Retrait d'une source (EF-RAG-10) --------------------------------------------------------


def test_ef_rag_10_retirer_une_source_retire_toutes_ses_portions(
    tmp_path: Path, corpus: Path
) -> None:
    m, _ = moteur(tmp_path)
    asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    autre = tmp_path / "autre"
    ecrire(autre, "note.md", "# Note\n\nLe phare est rouge et blanc.")
    asyncio.run(m.indexer("autre", ConnecteurDossier(autre)))
    assert set(m.sources()) == {"projet", "autre"}
    portions = m.sources()["projet"]["portions"]
    inscrire(tmp_path, Source(agent="principal", nom="projet", type="dossier", cible=str(corpus)))

    assert asyncio.run(m.retirer_source("projet")) == portions > 0
    assert set(m.sources()) == {"autre"}
    assert {r.portion.source for r in asyncio.run(m.rechercher("Douarnenez marée", 5))} == {"autre"}
    assert asyncio.run(m.rechercher("phare", 1))[0].portion.source == "autre"
    assert retirer(tmp_path, "principal", "projet") and charger(tmp_path).sources == []
    assert not retirer(tmp_path, "principal", "projet")
    # Réindexée plus tard, la source repart de zéro (son état a été oublié).
    assert asyncio.run(m.indexer("projet", ConnecteurDossier(corpus))).documents == 3


# --- Surveillance des sources (EF-RAG-03) -----------------------------------------------------


def test_ef_rag_03_reindexation_a_chaque_modification(tmp_path: Path, corpus: Path) -> None:
    config = tmp_path / "config"
    inscrire(config, Source(agent="principal", nom="projet", type="dossier", cible=str(corpus)))
    inscrire(config, Source(agent="principal", nom="absent", type="dossier",
                            cible=str(tmp_path / "demonte")))  # fmt: skip
    inscrire(config, Source(agent="autre", nom="x", type="dossier", cible=str(corpus)))
    m, _ = moteur(tmp_path)
    maintenant = [datetime.now(UTC)]
    surveillance = SurveillanceSources(
        "principal", tmp_path / "agent", config, lambda: m, horloge=lambda: maintenant[0]
    )
    assert Source(agent="a", nom="w", type="web", cible="https://x").intervalle == 24 * 60
    bilan = asyncio.run(surveillance.passage())
    assert bilan["projet"].startswith("3 documents")
    assert "erreur" in bilan["absent"]  # disque démonté : signalé, n'empêche rien
    assert "x" not in bilan  # source d'un autre agent

    # Avant l'intervalle : seule la source en erreur est retentée.
    ecrire(corpus, "docs/nouveau.md", "# Nouveau\n\nLe phare de Kerbel est automatisé.")
    assert set(asyncio.run(surveillance.passage())) == {"absent"}
    # Après 5 minutes : la modification est indexée sans action du propriétaire.
    maintenant[0] += timedelta(minutes=6)
    bilan = asyncio.run(surveillance.passage())
    assert bilan["projet"].startswith("1 documents")
    assert asyncio.run(m.rechercher("Kerbel automatisé", 1))[0].portion.chemin == "docs/nouveau.md"


def test_ef_rag_03_tache_de_fond_s_arrete_proprement(tmp_path: Path) -> None:
    passages: list[int] = []

    class Compteur(SurveillanceSources):
        async def passage(self) -> dict[str, str]:
            passages.append(1)
            raise RuntimeError("panne")  # n'arrête pas la boucle

    async def scenario() -> None:
        arret = asyncio.Event()
        s = Compteur("a", tmp_path, tmp_path, lambda: None)
        tache = asyncio.create_task(s.executer(arret, pas_s=0.01))
        await asyncio.sleep(0.05)
        arret.set()
        await tache

    asyncio.run(scenario())
    assert len(passages) >= 2


# --- Changement de modèle d'embedding (EF-RAG-13) ---------------------------------------------


class AutreEmbedder(FauxEmbedder):
    identifiant_modele = "faux@2"
    dimension = 32

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        return [v[:32] for v in await super().vectoriser(textes, requete)]


def test_ef_rag_13_reindexation_en_fond_ancien_index_actif_jusqu_a_la_fin(
    tmp_path: Path, corpus: Path
) -> None:
    ancien, _ = moteur(tmp_path)
    asyncio.run(ancien.indexer("projet", ConnecteurDossier(corpus)))
    assert not ancien.reconstruction_requise

    base = tmp_path / "agent" / "rag.db"
    nouveau = MoteurRag(base, AutreEmbedder(), embedder_precedent=FauxEmbedder())
    assert nouveau.reconstruction_requise
    # Pendant la reconstruction, l'ancien index sert toujours le niveau vectoriel.
    (resultat,) = asyncio.run(nouveau.rechercher("verrou à bail", 1))
    assert "vectoriel" in resultat.niveaux

    sans_precedent = MoteurRag(base, AutreEmbedder())
    (resultat,) = asyncio.run(sans_precedent.rechercher("verrou à bail", 1))
    assert "vectoriel" not in resultat.niveaux and resultat.niveaux  # texte et hashtags

    assert asyncio.run(nouveau.revectoriser(taille_lot=2)) == 4
    assert not nouveau.reconstruction_requise
    (resultat,) = asyncio.run(nouveau.rechercher("verrou à bail", 1))
    assert "vectoriel" in resultat.niveaux
    assert asyncio.run(nouveau.revectoriser()) == 0


def test_ef_rag_13_surveillance_lance_la_reconstruction(tmp_path: Path, corpus: Path) -> None:
    ancien, _ = moteur(tmp_path)
    asyncio.run(ancien.indexer("projet", ConnecteurDossier(corpus)))
    config = tmp_path / "config"
    inscrire(config, Source(agent="principal", nom="projet", type="dossier", cible=str(corpus)))
    nouveau = MoteurRag(tmp_path / "agent" / "rag.db", AutreEmbedder())
    s = SurveillanceSources("principal", tmp_path / "agent", config, lambda: nouveau)
    assert asyncio.run(s.passage())["(embedding)"] == "4 portions revectorisées"
    assert not nouveau.reconstruction_requise


# --- Citations (EF-RAG-09) -------------------------------------------------------------------


def test_ef_rag_09_la_reponse_doit_citer_ses_sources(tmp_path: Path, corpus: Path) -> None:
    from estran.core.outils import ConfigOutils
    from estran.modules.outils import RessourcesOutils
    from estran.modules.outils.internes import CONSIGNE_CITATION, ChercherDocuments

    m, _ = moteur(tmp_path)
    asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    ressources = RessourcesOutils(
        agent="principal", dossier_agent=tmp_path / "agent", config=ConfigOutils,
        systeme="linux", rag=lambda: m,  # type: ignore[arg-type, return-value]
    )  # fmt: skip
    outil = ChercherDocuments(ressources)
    assert "citer chaque source" in outil.decrire()["description"]
    sortie = asyncio.run(outil.executer({"requete": "marée Douarnenez"}, {}))
    assert sortie.startswith(CONSIGNE_CITATION)
    assert 'source="projet" chemin="docs/marees.md"' in sortie and "indexe_le=" in sortie
