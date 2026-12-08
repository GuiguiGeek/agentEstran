"""API locale HTTP (FastAPI) et interface web minimale (étape 1.8, ET-UI-01).

Servie par le superviseur (``estran superviseur``), ou seule par ``estran interface`` (sans
les commandes aux agents). Écoute sur l'interface de bouclage (ET-SEC-06) ; port choisi
dynamiquement s'il est occupé (ET-PLT-04). Voir ``docs/adr/0015-interface-minimale.md``.
"""

from estran.api.application import creer_application
from estran.api.donnees import ContexteApi
from estran.api.serveur import NOM_ADRESSE, ServeurApi, ouvrir_socket, verifier_hote

__all__ = [
    "NOM_ADRESSE",
    "ContexteApi",
    "ServeurApi",
    "creer_application",
    "ouvrir_socket",
    "verifier_hote",
]
