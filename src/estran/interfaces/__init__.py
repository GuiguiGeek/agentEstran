"""Contrats des modules (spécifications techniques, section 4).

Le noyau ne dépend que de ces protocoles. Chaque protocole porte un numéro de version
sémantique (ET-CTR-01) ; un plugin déclare la version qu'il implémente et le chargeur
refuse une version incompatible (ET-PLG-02).
"""

from estran.interfaces.base import CONTRATS, Contrat, contrat, version_compatible
from estran.interfaces.communication import BusMessages, Canal, PuitsEvenements
from estran.interfaces.erreurs import (
    ErreurConfiguration,
    ErreurEstran,
    ErreurPermanente,
    ErreurQuota,
    ErreurSecurite,
    ErreurTemporaire,
)
from estran.interfaces.modeles import (
    Compacteur,
    Curateur,
    FournisseurModele,
    Routeur,
    Validateur,
)
from estran.interfaces.outils import BacASable, Outil, PolitiqueApprobation
from estran.interfaces.rag import (
    Connecteur,
    Decoupeur,
    Embedder,
    Etiqueteur,
    Fusion,
    IndexTexte,
    IndexVectoriel,
)
from estran.interfaces.stockage import Bible, Kanban, Memoire
from estran.interfaces.systeme import Coffre, Plateforme

__all__ = [
    "CONTRATS",
    "BacASable",
    "Bible",
    "BusMessages",
    "Canal",
    "Coffre",
    "Compacteur",
    "Connecteur",
    "Contrat",
    "Curateur",
    "Decoupeur",
    "Embedder",
    "ErreurConfiguration",
    "ErreurEstran",
    "ErreurPermanente",
    "ErreurQuota",
    "ErreurSecurite",
    "ErreurTemporaire",
    "Etiqueteur",
    "FournisseurModele",
    "Fusion",
    "IndexTexte",
    "IndexVectoriel",
    "Kanban",
    "Memoire",
    "Outil",
    "Plateforme",
    "PolitiqueApprobation",
    "PuitsEvenements",
    "Routeur",
    "Validateur",
    "contrat",
    "version_compatible",
]
