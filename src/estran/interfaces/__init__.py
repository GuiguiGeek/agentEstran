"""Contrats des modules (spécifications techniques, section 4).

Le noyau ne dépend que de ces protocoles. Chaque protocole porte un numéro de version
sémantique (ET-CTR-01) ; un plugin déclare la version qu'il implémente et le chargeur
refuse une version incompatible (ET-PLG-02).
"""

from estran.interfaces.base import CONTRATS, Contrat, contrat, version_compatible
from estran.interfaces.communication import BusMessages, Canal, PuitsEvenements
from estran.interfaces.erreurs import (
    CarteIntrouvable,
    ConflitConcurrent,
    DependanceCyclique,
    ErreurConfiguration,
    ErreurEstran,
    ErreurPermanente,
    ErreurQuota,
    ErreurSecurite,
    ErreurTemporaire,
    TransitionInterdite,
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
from estran.interfaces.stockage import (
    Bible,
    Competences,
    Epopees,
    JournalBoucle,
    JournalCuration,
    Kanban,
    Memoire,
    RegistreAlertes,
    RegistreApprobations,
    RegistreConsommation,
    RegistrePlanification,
    SessionsProactives,
)
from estran.interfaces.systeme import Coffre, MesureMachine, Plateforme

__all__ = [
    "CONTRATS",
    "BacASable",
    "Bible",
    "BusMessages",
    "Canal",
    "CarteIntrouvable",
    "Coffre",
    "Compacteur",
    "Competences",
    "ConflitConcurrent",
    "Connecteur",
    "Contrat",
    "Curateur",
    "Decoupeur",
    "DependanceCyclique",
    "Embedder",
    "Epopees",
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
    "JournalBoucle",
    "JournalCuration",
    "Kanban",
    "Memoire",
    "MesureMachine",
    "Outil",
    "Plateforme",
    "PolitiqueApprobation",
    "PuitsEvenements",
    "RegistreAlertes",
    "RegistreApprobations",
    "RegistreConsommation",
    "RegistrePlanification",
    "Routeur",
    "SessionsProactives",
    "TransitionInterdite",
    "Validateur",
    "contrat",
    "version_compatible",
]
