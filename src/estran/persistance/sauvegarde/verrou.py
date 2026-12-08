"""Verrou d'instance : un agent ne tourne que sur une machine à la fois (ET-SAV-05, EF-MIG-05).

Le verrou vit dans le dépôt d'état, ``agents/<agent>/instance.lock`` : il est committé avec
chaque point de sauvegarde et voyage donc avec l'état. Une machine qui reprend un état copié
ou cloné voit quelle instance tournait et jusqu'à quand son bail court.

Règles :

- aucun verrou, ou verrou de cette machine : on le prend (ou on le renouvelle) ;
- verrou d'une autre machine encore valide : refus (``VerrouOccupe``) ;
- verrou d'une autre machine périmé : refus tant que le propriétaire n'a pas confirmé
  (``VerrouPerime``), puis reprise avec ``reprendre_perime=True``.

Le superviseur (étape 1.6) prend le verrou au démarrage d'un agent, le renouvelle avant
l'échéance et le libère à l'arrêt propre.

Une machine est identifiée par un ULID tiré une fois et rangé dans ``<données>/machine.json``
(le nom d'hôte seul ne suffit pas : deux machines peuvent porter le même). Ce fichier n'est
jamais exporté : une machine qui restaure un état garde sa propre identité.
"""

from __future__ import annotations

import json
import platform
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from estran.persistance.dossiers import verifier_nom_agent
from estran.persistance.export import ecrire_si_different, json_canonique
from estran.persistance.identifiants import nouvel_ulid
from estran.persistance.schema.socle import FORMAT_HORODATAGE

NOM_VERROU = "instance.lock"
DUREE_BAIL = timedelta(minutes=10)


@dataclass(frozen=True)
class IdentiteMachine:
    id: str
    nom: str
    systeme: str

    @classmethod
    def charger(cls, racine_donnees: Path) -> IdentiteMachine:
        """Identité de cette machine, créée au premier appel."""
        fichier = racine_donnees / "machine.json"
        try:
            donnees = json.loads(fichier.read_text(encoding="utf-8"))
            identifiant = str(donnees["id"])
        except (FileNotFoundError, KeyError, ValueError):
            identifiant = nouvel_ulid()
            ecrire_si_different(fichier, json_canonique({"id": identifiant}))
        return cls(identifiant, socket.gethostname(), platform.system().lower())

    def en_dict(self) -> dict[str, str]:
        return {"id": self.id, "nom": self.nom, "systeme": self.systeme}


@dataclass(frozen=True)
class InfoVerrou:
    agent: str
    machine_id: str
    machine_nom: str
    depuis: datetime
    echeance: datetime

    def perime(self, maintenant: datetime | None = None) -> bool:
        return (maintenant or datetime.now(UTC)) >= self.echeance

    def en_dict(self) -> dict[str, object]:
        return {
            "agent": self.agent,
            "machine": {"id": self.machine_id, "nom": self.machine_nom},
            "depuis": self.depuis.strftime(FORMAT_HORODATAGE),
            "echeance": self.echeance.strftime(FORMAT_HORODATAGE),
        }


class VerrouOccupe(RuntimeError):
    def __init__(self, info: InfoVerrou) -> None:
        super().__init__(
            f"L'agent {info.agent} tourne sur la machine {info.machine_nom} "
            f"(bail jusqu'au {info.echeance:%Y-%m-%d %H:%M} UTC)."
        )
        self.info = info


class VerrouPerime(RuntimeError):
    def __init__(self, info: InfoVerrou) -> None:
        super().__init__(
            f"L'agent {info.agent} était actif sur la machine {info.machine_nom} ; son bail a "
            f"expiré le {info.echeance:%Y-%m-%d %H:%M} UTC. Confirmez que cette instance est "
            "arrêtée avant de la reprendre ici."
        )
        self.info = info


def _date(texte: str) -> datetime:
    return datetime.strptime(texte, FORMAT_HORODATAGE).replace(tzinfo=UTC)


class VerrouInstance:
    """Verrou de l'agent ``agent`` dans le dépôt d'état ``depot``."""

    def __init__(
        self,
        depot: Path,
        agent: str,
        machine: IdentiteMachine,
        *,
        duree: timedelta = DUREE_BAIL,
    ) -> None:
        self.agent = verifier_nom_agent(agent)
        self.chemin = depot / "agents" / agent / NOM_VERROU
        self.machine = machine
        self.duree = duree

    def lire(self) -> InfoVerrou | None:
        try:
            donnees = json.loads(self.chemin.read_text(encoding="utf-8"))
            return InfoVerrou(
                agent=str(donnees["agent"]),
                machine_id=str(donnees["machine"]["id"]),
                machine_nom=str(donnees["machine"]["nom"]),
                depuis=_date(donnees["depuis"]),
                echeance=_date(donnees["echeance"]),
            )
        except FileNotFoundError:
            return None
        except (KeyError, TypeError, ValueError):
            # Fichier abîmé : traité comme un verrou périmé d'une machine inconnue.
            return InfoVerrou(
                self.agent,
                "?",
                "inconnue",
                datetime.min.replace(tzinfo=UTC),
                datetime.min.replace(tzinfo=UTC),
            )

    def a_moi(self, info: InfoVerrou | None = None) -> bool:
        info = info if info is not None else self.lire()
        return info is not None and info.machine_id == self.machine.id

    def acquerir(self, *, reprendre_perime: bool = False) -> InfoVerrou:
        maintenant = datetime.now(UTC)
        actuel = self.lire()
        depuis = maintenant
        if actuel is not None:
            if self.a_moi(actuel):
                depuis = actuel.depuis
            elif not actuel.perime(maintenant):
                raise VerrouOccupe(actuel)
            elif not reprendre_perime:
                raise VerrouPerime(actuel)
        info = InfoVerrou(
            self.agent, self.machine.id, self.machine.nom, depuis, maintenant + self.duree
        )
        ecrire_si_different(self.chemin, json_canonique(info.en_dict()))
        return info

    def renouveler(self) -> InfoVerrou:
        """Prolonge le bail ; échoue si une autre machine a pris le verrou entre-temps."""
        actuel = self.lire()
        if actuel is not None and not self.a_moi(actuel):
            raise VerrouOccupe(actuel)
        return self.acquerir()

    def liberer(self) -> None:
        if self.a_moi():
            self.chemin.unlink(missing_ok=True)


def verrous(depot: Path) -> list[InfoVerrou]:
    """Tous les verrous présents dans le dépôt d'état."""
    dossier = depot / "agents"
    if not dossier.is_dir():
        return []
    resultat = []
    for fichier in sorted(dossier.glob(f"*/{NOM_VERROU}")):
        info = VerrouInstance(depot, fichier.parent.name, IdentiteMachine("", "", "")).lire()
        if info is not None:
            resultat.append(info)
    return resultat
