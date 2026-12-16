"""Machine d'états des cartes et règles du kanban, en fonctions pures (EF-KAN, section 3).

Ce module ne touche à aucune base : il dit quelles transitions sont permises, à qui, et
comment le graphe des dépendances reste acyclique. L'implémentation du contrat ``Kanban``
(``estran.modules.kanban``) l'appelle avant chaque écriture.

Cycle de vie (spécifications fonctionnelles, section 3) :

- À faire → En cours : l'agent prend la carte, dépendances terminées (EF-KAN-07) ;
- En cours → En validation, puis Terminé si la validation réussit (EF-KAN-06) ;
- En validation → En cours : échec, escalade au niveau supérieur (EF-ROUT-05) ;
- En cours ⇄ En attente d'approbation : action sensible, approuvée ou refusée ;
- → Bloqué : escalades épuisées ou budget atteint (agent), ou à la main (propriétaire) ;
- Bloqué → À faire : le propriétaire débloque ;
- → Annulé : le propriétaire, depuis tout état non final ; état final.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from estran.interfaces.erreurs import TransitionInterdite
from estran.interfaces.types import Acteur, EtatCarte, ModeValidation, StatutEpopee

E = EtatCarte
A = Acteur

ETATS_FINAUX = frozenset({E.TERMINE, E.ANNULE})

#: États où une carte appartient à une boucle en cours : verrou requis pour l'agent, et
#: reprise possible quand le bail a expiré (ET-BUS-07).
ETATS_ACTIFS = frozenset({E.EN_COURS, E.EN_VALIDATION})

_AGENT = frozenset({A.AGENT})
_PROPRIETAIRE = frozenset({A.PROPRIETAIRE})
_TOUS = frozenset(Acteur)

#: (état de départ, état d'arrivée) → acteurs autorisés.
TRANSITIONS: Mapping[tuple[EtatCarte, EtatCarte], frozenset[Acteur]] = {
    (E.A_FAIRE, E.EN_COURS): _AGENT,
    (E.EN_COURS, E.EN_VALIDATION): _AGENT,
    (E.EN_VALIDATION, E.TERMINE): _AGENT,
    (E.EN_VALIDATION, E.EN_COURS): _AGENT,
    (E.EN_COURS, E.EN_ATTENTE_APPROBATION): _AGENT,
    (E.EN_ATTENTE_APPROBATION, E.EN_COURS): _TOUS,
    (E.EN_COURS, E.BLOQUE): _TOUS,
    (E.EN_VALIDATION, E.BLOQUE): _TOUS,
    (E.A_FAIRE, E.BLOQUE): _PROPRIETAIRE,
    (E.EN_ATTENTE_APPROBATION, E.BLOQUE): _PROPRIETAIRE,
    (E.BLOQUE, E.A_FAIRE): _PROPRIETAIRE,
    **{(depart, E.ANNULE): _PROPRIETAIRE for depart in E if depart not in ETATS_FINAUX},
}

#: Transitions réservées à une opération dédiée du kanban, jamais à ``transitionner`` :
#: démarrer passe par la prise de verrou, terminer et escalader par le verdict.
TRANSITIONS_DEDIEES: Mapping[tuple[EtatCarte, EtatCarte], str] = {
    (E.A_FAIRE, E.EN_COURS): "prendre_prochaine",
    (E.EN_VALIDATION, E.TERMINE): "conclure_validation",
    (E.EN_VALIDATION, E.EN_COURS): "conclure_validation",
}

NIVEAUX_PAR_DEFAUT: tuple[str, ...] = ("leger", "standard", "expert")
PLAFOND_ESCALADES_PAR_DEFAUT = 2

#: Mode de validation par défaut selon le niveau (EF-KAN-06) ; paramétrable.
MODES_PAR_DEFAUT: Mapping[str, ModeValidation] = {
    "leger": ModeValidation.AUTO_EVALUATION,
    "standard": ModeValidation.AUTO_EVALUATION,
    "expert": ModeValidation.HUMAIN,
}


def _nom(etat: EtatCarte) -> str:
    return {
        E.A_FAIRE: "À faire",
        E.EN_COURS: "En cours",
        E.EN_ATTENTE_APPROBATION: "En attente d'approbation",
        E.EN_VALIDATION: "En validation",
        E.TERMINE: "Terminé",
        E.BLOQUE: "Bloqué",
        E.ANNULE: "Annulé",
    }[etat]


def transition_permise(depart: EtatCarte, arrivee: EtatCarte, acteur: Acteur) -> bool:
    return acteur in TRANSITIONS.get((depart, arrivee), frozenset())


def verifier_transition(depart: EtatCarte, arrivee: EtatCarte, acteur: Acteur) -> None:
    """Lève ``TransitionInterdite`` avec un message lisible si la transition est refusée."""
    if depart in ETATS_FINAUX:
        raise TransitionInterdite(f"La carte est « {_nom(depart)} », un état final.")
    acteurs = TRANSITIONS.get((depart, arrivee))
    if acteurs is None:
        raise TransitionInterdite(
            f"Transition impossible : « {_nom(depart)} » vers « {_nom(arrivee)} »."
        )
    if acteur not in acteurs:
        qui = "au propriétaire" if acteur is A.AGENT else "à l'agent"
        raise TransitionInterdite(f"« {_nom(depart)} » vers « {_nom(arrivee)} » est réservé {qui}.")


def verifier_transition_generique(depart: EtatCarte, arrivee: EtatCarte, acteur: Acteur) -> None:
    """Comme ``verifier_transition``, en refusant les transitions à opération dédiée."""
    verifier_transition(depart, arrivee, acteur)
    operation = TRANSITIONS_DEDIEES.get((depart, arrivee))
    if operation is not None:
        raise TransitionInterdite(
            f"« {_nom(depart)} » vers « {_nom(arrivee)} » passe par « {operation} »."
        )


def peut_demarrer(etats_dependances: Iterable[EtatCarte]) -> bool:
    """EF-KAN-07 : une carte ne démarre que si toutes ses dépendances sont terminées."""
    return all(etat is E.TERMINE for etat in etats_dependances)


def cree_un_cycle(aretes: Mapping[str, Iterable[str]], carte: str, requise: str) -> bool:
    """Vrai si l'arête « ``carte`` requiert ``requise`` » fermerait un cycle.

    ``aretes`` associe à chaque carte les cartes qu'elle requiert. Il y a cycle si
    ``requise`` est ``carte`` ou requiert déjà ``carte``, directement ou non.
    """
    a_visiter = [requise]
    vues: set[str] = set()
    while a_visiter:
        courante = a_visiter.pop()
        if courante == carte:
            return True
        if courante in vues:
            continue
        vues.add(courante)
        a_visiter.extend(aretes.get(courante, ()))
    return False


def niveau_superieur(niveaux: Sequence[str], actuel: str | None) -> str | None:
    """Niveau suivant dans l'ordre configuré ; le plus haut reste le plus haut."""
    if not niveaux:
        return actuel
    if actuel not in niveaux:
        return niveaux[0] if actuel is None else actuel
    rang = niveaux.index(actuel)
    return niveaux[min(rang + 1, len(niveaux) - 1)]


def mode_par_defaut(
    niveau: str | None, modes: Mapping[str, ModeValidation] = MODES_PAR_DEFAUT
) -> ModeValidation:
    if niveau is not None and niveau in modes:
        return modes[niveau]
    return ModeValidation.AUTO_EVALUATION


def apres_echec_validation(nb_escalades: int, plafond: int) -> tuple[EtatCarte, int]:
    """État et compteur après un échec de validation (EF-ROUT-05, 06).

    L'échec compte une escalade ; au-delà du plafond, la carte passe « Bloqué ».
    """
    nouveau = nb_escalades + 1
    return (E.BLOQUE if nouveau > plafond else E.EN_COURS), nouveau


# --- Épopées (issue #139, ADR 0093) ----------------------------------------------------------


def statut_epopee(etats: Iterable[EtatCarte]) -> tuple[StatutEpopee, int, int]:
    """Statut, cartes terminées et total d'une épopée, d'après l'état de ses cartes.

    Les cartes annulées ne comptent pas. Terminée seulement si toutes les autres le sont (et
    qu'il y en a au moins une) ; bloquée si l'une l'est ; en cours dès qu'une a démarré ;
    à faire sinon, y compris sans carte.
    """
    comptees = [e for e in etats if e is not E.ANNULE]
    terminees = sum(e is E.TERMINE for e in comptees)
    total = len(comptees)
    if total and terminees == total:
        statut = StatutEpopee.TERMINE
    elif any(e is E.BLOQUE for e in comptees):
        statut = StatutEpopee.BLOQUE
    elif any(e is not E.A_FAIRE for e in comptees):
        statut = StatutEpopee.EN_COURS
    else:
        statut = StatutEpopee.A_FAIRE
    return statut, terminees, total
