"""Certificats HTTPS du système (ADR 0053).

Python vérifie par défaut les certificats avec sa propre liste d'autorités (``certifi``),
pas avec celle du système. Sur un poste d'entreprise, un proxy ou un antivirus qui inspecte
le HTTPS présente des certificats signés par une autorité interne, connue de Windows ou de
macOS mais pas de ``certifi`` : tout appel sortant (clé d'API, Telegram, modèles) échouait
alors en « connexion impossible ».

:func:`utiliser_magasin_systeme` fait passer toutes les connexions HTTPS du processus
(httpx, LiteLLM, urllib) par le magasin de certificats du système grâce à ``truststore``.
Elle est appelée au lancement de chaque processus : CLI, superviseur, agents, passerelle.
Pour revenir à ``certifi`` (diagnostic), lancer avec ``CERTIFICATS_ESTRAN=certifi`` ; le nom
ne commence pas par ``ESTRAN_``, préfixe réservé aux surcharges de ``estran.yaml``.
"""

from __future__ import annotations

import os

__all__ = ["VARIABLE", "magasin_actif", "utiliser_magasin_systeme"]

VARIABLE = "CERTIFICATS_ESTRAN"

_actif: str = "certifi"


def utiliser_magasin_systeme() -> str:
    """Branche le magasin du système ; rend « systeme » ou « certifi » (repli)."""
    global _actif
    if _actif == "systeme":
        return _actif
    if os.environ.get(VARIABLE, "").strip().lower() == "certifi":
        return _actif
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:  # module absent ou plateforme non prise en charge : on garde certifi
        return _actif
    _actif = "systeme"
    return _actif


def magasin_actif() -> str:
    return _actif
