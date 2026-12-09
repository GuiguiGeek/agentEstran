"""Dépôt d'état Git et points de sauvegarde (étape 1.7, ADR 0009).

- ``points`` : créer, lister et comparer les points de sauvegarde (ET-SAV-01, 02) ;
- ``restauration`` : restaurer un point, totalement ou par agent (ET-SAV-03, 04) ;
- ``verrou`` : verrou d'instance d'un agent, voyage avec l'état (ET-SAV-05) ;
- ``secrets`` : scanner lancé avant chaque commit (ET-VER-04) ;
- ``depot_git`` : opérations Git par dulwich, objets LFS (ET-VER-02, 03) ;
- ``distant``, ``chiffrement``, ``reglages_distant`` : envoi vers GitHub ou un dossier,
  miroir chiffré, clonage (EF-VER-06, 07, ADR 0041) ;
- ``migration_machine`` : analyse et import d'un état venu d'une autre machine, export en
  archive (EF-MIG-01 à 05, ADR 0042) ;
- ``export_depot``, ``arborescence``, ``manifeste``, ``brut`` : export déterministe et
  incrémental des bases vers l'arborescence de la section 5.4 (ET-VER-01, ET-SAV-02).
"""

from estran.persistance.sauvegarde.depot_git import Changement, DepotGit, ErreurDepot
from estran.persistance.sauvegarde.points import (
    DonneesAbsentes,
    InfoPoint,
    Pause,
    PointEnCours,
    PointsSauvegarde,
    ResultatPoint,
    SecretsDetectes,
)
from estran.persistance.sauvegarde.restauration import (
    ActionExterne,
    AgentsActifs,
    Apercu,
    ErreurRestauration,
    RapportRestauration,
    Restauration,
)
from estran.persistance.sauvegarde.secrets import Detection, ScannerSecrets
from estran.persistance.sauvegarde.verrou import (
    IdentiteMachine,
    InfoVerrou,
    VerrouInstance,
    VerrouOccupe,
    VerrouPerime,
    verrous,
)

__all__ = [
    "ActionExterne",
    "AgentsActifs",
    "Apercu",
    "Changement",
    "DepotGit",
    "Detection",
    "DonneesAbsentes",
    "ErreurDepot",
    "ErreurRestauration",
    "IdentiteMachine",
    "InfoPoint",
    "InfoVerrou",
    "Pause",
    "PointEnCours",
    "PointsSauvegarde",
    "RapportRestauration",
    "Restauration",
    "ResultatPoint",
    "ScannerSecrets",
    "SecretsDetectes",
    "VerrouInstance",
    "VerrouOccupe",
    "VerrouPerime",
    "verrous",
]
