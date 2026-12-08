"""Persistance d'Estran : bases SQLite, migrations, magasin d'objets et export (ET-DON).

Organisation (ADR 0002) :

- ``dossiers`` : arborescence unique des données sous un dossier racine (ET-DON-01) ;
- ``identifiants`` : ULID triables dans le temps (spécifications techniques, 5.1) ;
- ``moteur`` : moteurs SQLAlchemy en mode WAL et sauvegarde à chaud (ET-DON-02) ;
- ``schema`` : tables de ``agent.db`` et ``commun.db`` ;
- ``migrations`` : migrations Alembic versionnées et réversibles (ET-DON-04) ;
- ``objets`` : magasin adressé par contenu SHA-256 (ET-DON-03) ;
- ``export`` : sérialisation déterministe et incrémentale, base de l'export Git
  (ET-VER-01, ET-SAV-02).

Ce paquet est une couche d'infrastructure : le noyau (``estran.core``) et les contrats
(``estran.interfaces``) ne l'importent pas. Les modules qui implémentent les contrats de
stockage (kanban, mémoire, bible…) s'appuient sur lui.
"""

from estran.persistance.dossiers import DossierDonnees, resoudre_racine
from estran.persistance.identifiants import horodatage_ulid, nouvel_ulid
from estran.persistance.installation import etats, fabrique_sessions, initialiser
from estran.persistance.migration import Base, EtatMigration, etat, migrer, revenir
from estran.persistance.moteur import creer_moteur, sauvegarder_a_chaud
from estran.persistance.objets import MagasinObjets

__all__ = [
    "Base",
    "DossierDonnees",
    "EtatMigration",
    "MagasinObjets",
    "creer_moteur",
    "etat",
    "etats",
    "fabrique_sessions",
    "horodatage_ulid",
    "initialiser",
    "migrer",
    "nouvel_ulid",
    "resoudre_racine",
    "revenir",
    "sauvegarder_a_chaud",
]
