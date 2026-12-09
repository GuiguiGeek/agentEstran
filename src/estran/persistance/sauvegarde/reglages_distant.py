"""Réglages du dépôt distant, reliés depuis l'interface ou la ligne de commande (EF-VER-07).

Le choix du propriétaire (adresse, fréquence, chiffrement) est gardé dans
``<données>/distant.json`` : il est propre à cette machine (une machine restaurée peut
envoyer ailleurs) et ne demande pas de réécrire ``estran.yaml``, dont les valeurs ne servent
plus que de réglage initial. Le jeton et la clé de chiffrement vont au coffre, jamais ici.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from estran.core.config import ConfigDepotEtat, FrequenceSynchro
from estran.interfaces.systeme import Coffre
from estran.persistance.sauvegarde.chiffrement import Chiffreur, ErreurChiffrement
from estran.persistance.sauvegarde.distant import (
    Distant,
    ErreurDistant,
    EtatSynchro,
    Synchronisation,
    verifier_adresse,
    verifier_github,
)

NOM_REGLAGES = "distant.json"

#: Délai entre deux envois selon la fréquence ; ``None`` : seulement à la demande.
INTERVALLES: dict[FrequenceSynchro, timedelta | None] = {
    FrequenceSynchro.APRES_POINT: timedelta(0),
    FrequenceSynchro.HORAIRE: timedelta(hours=1),
    FrequenceSynchro.QUOTIDIENNE: timedelta(days=1),
    FrequenceSynchro.MANUELLE: None,
}

LIBELLES: dict[FrequenceSynchro, str] = {
    FrequenceSynchro.APRES_POINT: "après chaque point de sauvegarde",
    FrequenceSynchro.HORAIRE: "toutes les heures",
    FrequenceSynchro.QUOTIDIENNE: "une fois par jour",
    FrequenceSynchro.MANUELLE: "à la demande seulement",
}


@dataclass(frozen=True)
class ReglagesDistant:
    url: str | None
    frequence: FrequenceSynchro
    chiffrement: bool
    secret_jeton: str
    secret_cle: str

    @classmethod
    def charger(cls, racine: Path, config: ConfigDepotEtat) -> ReglagesDistant:
        base = cls(
            url=config.distant,
            frequence=config.frequence,
            chiffrement=config.chiffrement,
            secret_jeton=config.secret_jeton,
            secret_cle=config.secret_cle_chiffrement,
        )
        try:
            donnees: Any = json.loads((racine / NOM_REGLAGES).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return base
        if not isinstance(donnees, dict):
            return base
        try:
            frequence = FrequenceSynchro(donnees.get("frequence", base.frequence))
        except ValueError:
            frequence = base.frequence
        return replace(
            base,
            url=donnees.get("url") or None,
            frequence=frequence,
            chiffrement=bool(donnees.get("chiffrement", base.chiffrement)),
        )

    def enregistrer(self, racine: Path) -> None:
        donnees = {
            "url": self.url,
            "frequence": self.frequence.value,
            "chiffrement": self.chiffrement,
        }
        chemin = racine / NOM_REGLAGES
        provisoire = chemin.with_name(chemin.name + ".tmp")
        provisoire.write_text(
            json.dumps(donnees, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        provisoire.replace(chemin)


def chiffreur_du_coffre(coffre: Coffre, nom: str) -> Chiffreur | None:
    valeur = coffre.lire(nom)
    return Chiffreur.depuis_cle_texte(valeur) if valeur else None


@dataclass(frozen=True)
class Liaison:
    reglages: ReglagesDistant
    #: Phrase de récupération d'une clé tout juste créée : à montrer une seule fois.
    phrase: str | None
    depot_github: str | None


def relier(
    racine: Path,
    config: ConfigDepotEtat,
    coffre: Coffre,
    *,
    url: str,
    jeton: str | None,
    frequence: FrequenceSynchro,
    chiffrement: bool,
    verifier: bool = True,
) -> Liaison:
    """Vérifie puis enregistre le distant ; crée la clé de chiffrement au premier besoin."""
    distant = verifier_adresse(url)
    actuels = ReglagesDistant.charger(racine, config)
    jeton = jeton or coffre.lire(actuels.secret_jeton)
    info = verifier_github(distant, jeton) if verifier else None
    if distant.est_http and not distant.github and not jeton:
        raise ErreurDistant("Jeton d'accès manquant pour ce dépôt.")
    if jeton:
        coffre.ecrire(actuels.secret_jeton, jeton)
    phrase = None
    if chiffrement and coffre.lire(actuels.secret_cle) is None:
        chiffreur = Chiffreur.generer()
        coffre.ecrire(actuels.secret_cle, chiffreur.cle_texte())
        phrase = chiffreur.phrase()
    reglages = replace(actuels, url=distant.url, frequence=frequence, chiffrement=chiffrement)
    reglages.enregistrer(racine)
    return Liaison(reglages, phrase, info.nom_complet if info else None)


def delier(racine: Path, config: ConfigDepotEtat) -> ReglagesDistant:
    """Oublie le distant (le jeton et la clé restent au coffre : la clé lit d'anciens envois)."""
    reglages = replace(ReglagesDistant.charger(racine, config), url=None)
    reglages.enregistrer(racine)
    return reglages


def synchronisation(
    racine: Path, depot: Path, config: ConfigDepotEtat, coffre: Coffre
) -> Synchronisation | None:
    """La synchronisation configurée, ou ``None`` si aucun distant n'est relié."""
    reglages = ReglagesDistant.charger(racine, config)
    if not reglages.url:
        return None
    chiffreur = None
    if reglages.chiffrement:
        chiffreur = chiffreur_du_coffre(coffre, reglages.secret_cle)
        if chiffreur is None:
            raise ErreurChiffrement(
                "Chiffrement demandé mais clé absente du coffre : reliez à nouveau le dépôt "
                "distant, ou saisissez la phrase de récupération (« estran depot cle »)."
            )
    return Synchronisation(
        depot, Distant(reglages.url), coffre.lire(reglages.secret_jeton), chiffreur
    )


def envoi_du(reglages: ReglagesDistant, etat: EtatSynchro, tete: str | None) -> bool:
    """Faut-il envoyer maintenant ? Jamais sans distant, ni en manuel, ni sans nouveau point."""
    intervalle = INTERVALLES[reglages.frequence]
    if not reglages.url or intervalle is None or tete is None:
        return False
    if etat.tete_envoyee == tete and etat.distant == Distant(reglages.url).affichable():
        return False
    if etat.derniere is None or intervalle == timedelta(0):
        return True
    try:
        derniere = datetime.fromisoformat(etat.derniere)
    except ValueError:
        return True
    return datetime.now(UTC) - derniere >= intervalle


def resume(racine: Path, depot: Path, config: ConfigDepotEtat, coffre: Coffre) -> dict[str, Any]:
    """État affiché par l'interface et ``estran depot etat``."""
    reglages = ReglagesDistant.charger(racine, config)
    etat = EtatSynchro.charger(depot / ".git")
    chiffreur = chiffreur_du_coffre(coffre, reglages.secret_cle) if reglages.chiffrement else None
    return {
        "relie": bool(reglages.url),
        "url": Distant(reglages.url).affichable() if reglages.url else None,
        "github": bool(reglages.url and Distant(reglages.url).github),
        "frequence": reglages.frequence.value,
        "frequence_libelle": LIBELLES[reglages.frequence],
        "chiffrement": reglages.chiffrement,
        "cle": chiffreur.empreinte() if chiffreur else None,
        "jeton_present": coffre.lire(reglages.secret_jeton) is not None,
        "derniere": etat.derniere,
        "derniere_erreur": etat.derniere_erreur,
    }
