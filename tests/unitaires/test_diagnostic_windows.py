"""Correctifs de l'essai sous Windows (ADR 0053) : diagnostic réseau, certificats du système,
lectures discrètes, relève du kanban partagé, erreurs de l'interface."""

from __future__ import annotations

import asyncio
import ssl
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from estran import certificats
from estran.core.config import ConfigTelemetrie
from estran.core.evenements import BusEvenements, bus_du_processus
from estran.core.registre_modeles import Fournisseur
from estran.diagnostic_reseau import diagnostiquer
from estran.interfaces.types import Evenement, StatutEvenement, nouvel_id_trace
from estran.modules.assistant.verifications import verifier_cle, verifier_telegram


class _Puits:
    def __init__(self) -> None:
        self.recus: list[Evenement] = []

    def recevoir(self, evenement: Evenement) -> None:
        self.recus.append(evenement)

    async def vider(self) -> None:
        return None


def _evenement(
    nom: str, duree_ms: float, statut: StatutEvenement = StatutEvenement.OK
) -> Evenement:
    debut = datetime(2026, 12, 10, tzinfo=UTC)
    return Evenement(
        id_trace=nouvel_id_trace(),
        module=nom.split(".")[0],
        nom=nom,
        debut=debut,
        fin=debut + timedelta(milliseconds=duree_ms),
        statut=statut,
    )


def test_les_lectures_banales_ne_sont_tracees_qu_en_erreur_ou_si_lentes() -> None:
    bus = BusEvenements(discretes=["kanban.lister"], seuil_lent_ms=250)
    puits = _Puits()
    bus.brancher(puits)
    bus.emettre(_evenement("kanban.lister", 2))
    bus.emettre(_evenement("kanban.lister", 900))
    bus.emettre(_evenement("kanban.lister", 1, StatutEvenement.ERREUR))
    bus.emettre(_evenement("kanban.transitionner", 1))
    assert [(e.nom, e.statut) for e in puits.recus] == [
        ("kanban.lister", StatutEvenement.OK),
        ("kanban.lister", StatutEvenement.ERREUR),
        ("kanban.transitionner", StatutEvenement.OK),
    ]
    assert bus.ecartes == 1


def test_le_bus_du_processus_suit_la_configuration() -> None:
    defaut = bus_du_processus(ConfigTelemetrie())
    assert "kanban.lister" in defaut.discretes
    tout = bus_du_processus(ConfigTelemetrie(operations_discretes=[]))
    assert not tout.discretes


def _connexion(message: str, cause: BaseException | None = None) -> httpx.ConnectError:
    exc = httpx.ConnectError(message)
    exc.__cause__ = cause
    return exc


@pytest.mark.parametrize(
    ("exc", "resume", "mot"),
    [
        (
            _connexion(
                "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed",
                ssl.SSLCertVerificationError("self-signed certificate in certificate chain"),
            ),
            "certificat",
            "certmgr",
        ),
        (_connexion("[Errno 11001] getaddrinfo failed"), "nom de domaine", "DNS"),
        (httpx.ConnectTimeout("timed out"), "délai", "pare-feu"),
        (_connexion("[WinError 10061] connexion refusée (refused)"), "refusée", "port"),
        (httpx.ProxyError("407 Proxy Authentication Required"), "proxy", "HTTPS_PROXY"),
        (
            _connexion("[WinError 10013] forbidden by its access permissions"),
            "interdite",
            "pare-feu",
        ),
    ],
)
def test_le_diagnostic_reconnait_la_panne(exc: Exception, resume: str, mot: str) -> None:
    diagnostic = diagnostiquer(exc, "Google")
    assert resume in diagnostic.resume
    assert diagnostic.causes and all(c.resolution for c in diagnostic.causes)
    assert any(mot in c.cause or mot in c.resolution for c in diagnostic.causes)
    assert type(exc).__name__ in diagnostic.detail


def test_la_verification_donne_causes_et_erreur_exacte() -> None:
    def panne(requete: httpx.Request) -> httpx.Response:
        raise _connexion(
            "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local "
            "issuer certificate",
        )

    resultat = asyncio.run(
        verifier_cle(Fournisseur.GOOGLE, "AIza-cle", transport=httpx.MockTransport(panne))
    )
    donnees = resultat.en_dict()
    assert not donnees["ok"]
    assert donnees["message"] == "Impossible de joindre Google : certificat HTTPS refusé."
    assert len(donnees["causes"]) >= 2
    assert "CERTIFICATE_VERIFY_FAILED" in donnees["detail_technique"]
    telegram = asyncio.run(
        verifier_telegram("123456:" + "a" * 35, transport=httpx.MockTransport(panne))
    )
    assert "certificat" in telegram.message and telegram.causes


def test_certificats_du_systeme(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(certificats, "_actif", "certifi")
    monkeypatch.setenv(certificats.VARIABLE, "certifi")
    assert certificats.utiliser_magasin_systeme() == "certifi"
    appels: list[str] = []
    import truststore

    monkeypatch.setattr(truststore, "inject_into_ssl", lambda: appels.append("injecte"))
    monkeypatch.delenv(certificats.VARIABLE)
    assert certificats.utiliser_magasin_systeme() == "systeme"
    assert certificats.utiliser_magasin_systeme() == "systeme"
    assert appels == ["injecte"] and certificats.magasin_actif() == "systeme"
