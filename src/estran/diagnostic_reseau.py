"""Diagnostic d'un appel sortant qui échoue (ADR 0053).

Un « connexion impossible » ne dit rien à qui doit réparer. :func:`diagnostiquer` lit
l'exception (et ses causes chaînées) pour reconnaître la panne la plus probable, puis rend
la liste des causes possibles, chacune avec sa résolution, la plus probable en premier, et
le détail technique exact pour qui veut chercher plus loin.
"""

from __future__ import annotations

import os
import ssl
from dataclasses import dataclass, field
from typing import Any

__all__ = ["Cause", "Diagnostic", "diagnostiquer"]


@dataclass(frozen=True)
class Cause:
    cause: str
    resolution: str

    def en_dict(self) -> dict[str, str]:
        return {"cause": self.cause, "resolution": self.resolution}


@dataclass
class Diagnostic:
    #: Résumé court : « certificat refusé », « nom de domaine introuvable »…
    resume: str
    causes: list[Cause] = field(default_factory=list)
    #: Type et message de l'exception d'origine.
    detail: str = ""


def _chaine(exc: BaseException) -> list[BaseException]:
    vues: list[BaseException] = []
    courant: BaseException | None = exc
    while courant is not None and courant not in vues and len(vues) < 10:
        vues.append(courant)
        courant = courant.__cause__ or courant.__context__
    return vues


def _detail(chaine: list[BaseException]) -> str:
    parties = []
    for e in chaine:
        texte = str(e).strip()
        parties.append(f"{type(e).__name__}: {texte}" if texte else type(e).__name__)
    return " ← ".join(dict.fromkeys(parties))[:600]


_PROXY = Cause(
    "Un proxy d'entreprise est nécessaire pour sortir sur Internet et Estran ne le connaît pas.",
    "Renseignez l'adresse du proxy dans la variable d'environnement HTTPS_PROXY (par exemple "
    "http://proxy.entreprise:8080) puis relancez Estran. Sous Windows : Paramètres > Système > "
    "Informations système > Paramètres système avancés > Variables d'environnement. Un proxy "
    "configuré seulement par script automatique (fichier PAC) n'est pas lu.",
)
_PARE_FEU = Cause(
    "Un pare-feu ou un antivirus bloque les connexions sortantes du cœur d'Estran.",
    "Autorisez « estran-coeur » (ou python) à accéder à Internet dans le pare-feu Windows ou "
    "dans votre antivirus, puis réessayez.",
)
_INTERNET = Cause(
    "Cette machine n'a pas accès à Internet en ce moment.",
    "Ouvrez une page web dans un navigateur pour vérifier ; reconnectez le Wi-Fi ou le câble.",
)
_SERVICE = Cause(
    "Le service distant est momentanément indisponible.",
    "Réessayez dans quelques minutes.",
)


def diagnostiquer(exc: BaseException, nom: str = "le service") -> Diagnostic:
    """Causes probables d'un échec de connexion vers ``nom``, la plus probable d'abord."""
    chaine = _chaine(exc)
    detail = _detail(chaine)
    texte = detail.lower()
    noms_types = {type(e).__name__ for e in chaine}
    proxy_defini = any(os.environ.get(v) for v in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY"))

    if any(isinstance(e, ssl.SSLCertVerificationError) for e in chaine) or (
        "certificate verify failed" in texte or "certificate_verify_failed" in texte
    ):
        return Diagnostic(
            "certificat HTTPS refusé",
            [
                Cause(
                    "Un proxy ou un antivirus de l'entreprise inspecte le HTTPS et présente son "
                    "propre certificat, que le cœur d'Estran ne reconnaît pas.",
                    "Estran utilise désormais les certificats du système : vérifiez que "
                    "l'autorité de votre entreprise est installée dans Windows (certmgr.msc > "
                    "Autorités de certification racines de confiance), sinon demandez-la à "
                    "votre service informatique. Pour un antivirus (Avast, Kaspersky, ESET…), "
                    "vous pouvez aussi désactiver l'analyse HTTPS pour Estran.",
                ),
                Cause(
                    "L'horloge de cette machine est fausse : les certificats paraissent expirés "
                    "ou pas encore valides.",
                    "Réglez la date et l'heure automatiquement dans les paramètres du système.",
                ),
                _PROXY,
            ],
            detail,
        )
    if "proxyerror" in texte.replace(" ", "") or "ProxyError" in noms_types:
        return Diagnostic(
            "le proxy refuse la connexion",
            [
                Cause(
                    "Le proxy indiqué dans HTTPS_PROXY est injoignable ou demande une "
                    "authentification.",
                    "Vérifiez l'adresse et le port de HTTPS_PROXY ; s'il faut un identifiant, "
                    "écrivez-le sous la forme http://identifiant:motdepasse@proxy:8080.",
                ),
                _PARE_FEU,
            ],
            detail,
        )
    if any(
        m in texte
        for m in ("getaddrinfo", "name or service not known", "nodename nor servname",
                  "temporary failure in name resolution", "no address associated", "11001")
    ):  # fmt: skip
        causes = [_INTERNET, _PROXY] if not proxy_defini else [_INTERNET]
        causes.insert(
            0,
            Cause(
                "Le nom du service n'a pas pu être traduit en adresse (DNS) : réseau coupé, "
                "ou réseau d'entreprise qui n'autorise la sortie que par un proxy.",
                "Vérifiez la connexion à Internet ; sur un réseau d'entreprise, renseignez "
                "HTTPS_PROXY (voir ci-dessous).",
            ),
        )
        return Diagnostic("nom de domaine introuvable", causes, detail)
    if (
        "TimeoutException" in noms_types
        or any("timeout" in n.lower() for n in noms_types)
        or ("timed out" in texte)
    ):
        causes = [_PARE_FEU, _INTERNET, _SERVICE]
        if not proxy_defini:
            causes.insert(1, _PROXY)
        return Diagnostic("pas de réponse dans le délai", causes, detail)
    if any(m in texte for m in ("refused", "10061", "actively refused")):
        return Diagnostic(
            "connexion refusée",
            [
                Cause(
                    "Rien n'écoute à cette adresse : service arrêté, mauvais port, ou proxy "
                    "arrêté.",
                    "Vérifiez l'adresse et le port ; pour un serveur local, qu'il est lancé.",
                ),
                _PARE_FEU,
            ],
            detail,
        )
    if any(m in texte for m in ("10013", "forbidden by its access permissions", "permission")):
        return Diagnostic("connexion interdite par le système", [_PARE_FEU, _PROXY], detail)
    causes = (
        [_PROXY, _PARE_FEU, _INTERNET, _SERVICE]
        if not proxy_defini
        else [_PARE_FEU, _INTERNET, _SERVICE]
    )
    return Diagnostic("connexion impossible", causes, detail)


def en_dict(diagnostic: Diagnostic) -> dict[str, Any]:
    return {
        "resume": diagnostic.resume,
        "causes": [c.en_dict() for c in diagnostic.causes],
        "detail": diagnostic.detail,
    }
