"""Kanban sur SQLite : implémentation par défaut du contrat ``Kanban`` (étape 1.2).

Les règles (machine d'états, dépendances acycliques, escalades) viennent de
``estran.core.kanban`` ; ce module les applique à la table ``carte`` de ``agent.db``.

Concurrence (ET-BUS-07) :

- chaque opération est une transaction ``BEGIN IMMEDIATE`` : les écrivains passent un par un,
  ce qui rend atomiques la vérification d'acyclicité et la prise de carte ;
- chaque écriture sur une carte est une mise à jour conditionnelle sur sa ``revision`` : si
  un autre processus l'a changée entre la lecture et l'écriture, ``ConflitConcurrent`` ;
- le verrou d'une carte est un bail (``verrou_agent``, ``verrou_echeance``) pris par mise à
  jour conditionnelle ; un bail expiré libère la carte, qui est alors reprise en priorité.

L'API du contrat est asynchrone ; le travail SQLite, bref, tourne dans un fil à part
(``asyncio.to_thread``) pour ne pas bloquer la boucle d'événements.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar, cast

from sqlalchemy import CursorResult, case, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from estran.core.kanban import (
    ETATS_ACTIFS,
    ETATS_FINAUX,
    MODES_PAR_DEFAUT,
    NIVEAUX_PAR_DEFAUT,
    PLAFOND_ESCALADES_PAR_DEFAUT,
    apres_echec_validation,
    cree_un_cycle,
    mode_par_defaut,
    niveau_superieur,
    statut_epopee,
    verifier_transition,
    verifier_transition_generique,
)
from estran.interfaces.erreurs import (
    CarteIntrouvable,
    ConflitConcurrent,
    DependanceCyclique,
    ErreurPermanente,
    TransitionInterdite,
)
from estran.interfaces.types import Acteur, Carte, EtatCarte, ModeValidation
from estran.interfaces.types import Epopee as ModeleEpopee
from estran.persistance.identifiants import nouvel_ulid
from estran.persistance.magasin import MagasinSQLite
from estran.persistance.schema.agent import Carte as LigneCarte
from estran.persistance.schema.agent import (
    Dependance,
    Epopee,
    EpopeeDependance,
    Projet,
    TransitionCarte,
)
from estran.persistance.schema.socle import maintenant

__all__ = ["CHAMPS_MODIFIABLES", "KanbanSQLite"]

#: Champs qu'un propriétaire (ou l'agent qui tient le verrou) peut modifier (EF-KAN-05).
CHAMPS_MODIFIABLES = frozenset(
    {"titre", "description", "priorite", "niveau", "budget", "echeance", "criteres",
     "mode_validation", "agent", "epopee"}
)  # fmt: skip

#: Transitions après lesquelles plus aucune boucle ne tient la carte.
_LIBERENT_LE_VERROU = frozenset(
    {EtatCarte.A_FAIRE, EtatCarte.EN_ATTENTE_APPROBATION, EtatCarte.BLOQUE, EtatCarte.ANNULE,
     EtatCarte.TERMINE}
)  # fmt: skip


#: États d'une carte créée par ``consigner`` (rapport fait, proposition à valider).
_ETATS_CONSIGNABLES = frozenset({EtatCarte.TERMINE, EtatCarte.BLOQUE})


class KanbanSQLite(MagasinSQLite):
    """Kanban d'un agent, stocké dans son ``agent.db`` (déjà migrée)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Kanban": "0.3.0", "Epopees": "0.1.0"}

    def __init__(
        self,
        chemin: Path,
        *,
        niveaux: Sequence[str] = NIVEAUX_PAR_DEFAUT,
        plafond_escalades: int = PLAFOND_ESCALADES_PAR_DEFAUT,
        modes_par_niveau: Mapping[str, ModeValidation] = MODES_PAR_DEFAUT,
        horloge: Callable[[], datetime] = maintenant,
    ) -> None:
        super().__init__(chemin)
        self._niveaux = tuple(niveaux)
        self._plafond = plafond_escalades
        self._modes = dict(modes_par_niveau)
        self._horloge = horloge

    def definir_niveaux(self, niveaux: Sequence[str]) -> None:
        """Ordre des niveaux pour les escalades (EF-ROUT-01), relu à chaud depuis roles.yaml."""
        self._niveaux = tuple(niveaux)

    def definir_plafond_escalades(self, plafond: int) -> None:
        """Plafond d'escalades par carte (EF-ROUT-06), relu à chaud depuis routage.yaml."""
        self._plafond = plafond

    # --- API du contrat -------------------------------------------------------------------

    async def creer(self, carte: Carte) -> str:
        return await asyncio.to_thread(self._dans_transaction, self._creer, carte)

    async def lire(self, id_carte: str) -> Carte:
        return await asyncio.to_thread(self._dans_lecture, self._lire, id_carte)

    async def lister(self, projet: str | None = None, etat: EtatCarte | None = None) -> list[Carte]:
        return await asyncio.to_thread(self._dans_lecture, self._lister, projet, etat)

    async def modifier(
        self, id_carte: str, champs: dict[str, Any], *, acteur: Acteur = Acteur.PROPRIETAIRE,
        agent: str | None = None,
    ) -> Carte:  # fmt: skip
        return await asyncio.to_thread(
            self._dans_transaction, self._modifier, id_carte, champs, acteur, agent
        )

    async def reordonner(self, ids_cartes: Sequence[str]) -> None:
        await asyncio.to_thread(self._dans_transaction, self._reordonner, list(ids_cartes))

    async def ajouter_dependance(self, id_carte: str, id_requise: str) -> None:
        await asyncio.to_thread(self._dans_transaction, self._ajouter_dependance, id_carte,
                                id_requise)  # fmt: skip

    async def retirer_dependance(self, id_carte: str, id_requise: str) -> None:
        await asyncio.to_thread(self._dans_transaction, self._retirer_dependance, id_carte,
                                id_requise)  # fmt: skip

    async def transitionner(
        self, id_carte: str, vers: EtatCarte, *, acteur: Acteur = Acteur.PROPRIETAIRE,
        agent: str | None = None, motif: str | None = None,
    ) -> Carte:  # fmt: skip
        return await asyncio.to_thread(
            self._dans_transaction, self._transitionner, id_carte, vers, acteur, agent, motif
        )

    async def prendre_prochaine(
        self, agent: str, bail_s: int, projet: str | None = None
    ) -> Carte | None:
        return await asyncio.to_thread(
            self._dans_transaction, self._prendre_prochaine, agent, bail_s, projet
        )

    async def conclure_validation(
        self, id_carte: str, agent: str, valide: bool, motif: str = ""
    ) -> Carte:
        return await asyncio.to_thread(
            self._dans_transaction, self._conclure_validation, id_carte, agent, valide, motif
        )

    async def verrouiller(self, id_carte: str, agent: str, bail_s: int) -> bool:
        return await asyncio.to_thread(
            self._dans_transaction, self._verrouiller, id_carte, agent, bail_s
        )

    async def liberer(self, id_carte: str, agent: str) -> None:
        await asyncio.to_thread(self._dans_transaction, self._liberer, id_carte, agent)

    async def eligible(self, agent: str, projet: str | None = None) -> bool:
        return await asyncio.to_thread(self._dans_lecture, self._eligible, agent, projet)

    async def consigner(self, carte: Carte, agent: str) -> str:
        return await asyncio.to_thread(self._dans_transaction, self._consigner, carte, agent)

    # --- Épopées (contrat Epopees, ADR 0093) ------------------------------------------------

    async def creer_epopee(self, epopee: ModeleEpopee) -> str:
        return await asyncio.to_thread(self._dans_transaction, self._creer_epopee, epopee)

    async def lire_epopee(self, id_epopee: str) -> ModeleEpopee:
        return await asyncio.to_thread(self._dans_lecture, self._lire_epopee, id_epopee)

    async def lister_epopees(self, projet: str | None = None) -> list[ModeleEpopee]:
        return await asyncio.to_thread(self._dans_lecture, self._lister_epopees, projet)

    async def ajouter_dependance_epopee(self, id_epopee: str, id_requise: str) -> None:
        await asyncio.to_thread(
            self._dans_transaction, self._ajouter_dependance_epopee, id_epopee, id_requise
        )

    async def retirer_dependance_epopee(self, id_epopee: str, id_requise: str) -> None:
        await asyncio.to_thread(
            self._dans_transaction, self._retirer_dependance_epopee, id_epopee, id_requise
        )

    # --- Outils internes ------------------------------------------------------------------

    @staticmethod
    def _ligne(session: Session, id_carte: str) -> LigneCarte:
        ligne = session.get(LigneCarte, id_carte, populate_existing=True)
        if ligne is None:
            raise CarteIntrouvable(f"Carte introuvable : {id_carte}")
        return ligne

    @staticmethod
    def _dependances(session: Session, ids: Sequence[str]) -> dict[str, list[str]]:
        resultat: dict[str, list[str]] = {i: [] for i in ids}
        requete = (
            select(Dependance.carte_id, Dependance.carte_requise_id)
            .where(Dependance.carte_id.in_(ids))
            .order_by(Dependance.carte_requise_id)
        )
        for carte_id, requise in session.execute(requete):
            resultat[carte_id].append(requise)
        return resultat

    def _modele(self, session: Session, ligne: LigneCarte) -> Carte:
        return self._modeles(session, [ligne])[0]

    def _modeles(self, session: Session, lignes: Sequence[LigneCarte]) -> list[Carte]:
        ids_projets = {ligne.projet_id for ligne in lignes}
        noms = dict(
            session.execute(select(Projet.id, Projet.nom).where(Projet.id.in_(ids_projets))).all()
        )
        deps = self._dependances(session, [ligne.id for ligne in lignes])
        return [
            Carte(
                id=ligne.id,
                projet=noms[ligne.projet_id],
                titre=ligne.titre,
                description=ligne.description,
                etat=EtatCarte(ligne.etat),
                priorite=ligne.priorite,
                niveau=ligne.niveau,
                budget=ligne.budget,
                echeance=ligne.echeance,
                criteres=list(ligne.criteres),
                mode_validation=ModeValidation(ligne.mode_validation),
                auteur=ligne.auteur,
                demande=ligne.demande,
                agent=ligne.agent,
                parent=ligne.parent_id,
                epopee=ligne.epopee_id,
                dependances=deps[ligne.id],
                nb_escalades=ligne.nb_escalades,
                rang=ligne.rang,
                motif=ligne.motif,
                verrou_agent=ligne.verrou_agent,
                verrou_echeance=ligne.verrou_echeance,
                revision=ligne.revision,
            )
            for ligne in lignes
        ]

    def _ecrire(self, session: Session, ligne: LigneCarte, **valeurs: Any) -> LigneCarte:
        """Mise à jour conditionnelle : n'aboutit que si la carte n'a pas changé entre-temps."""
        resultat = cast(
            CursorResult[Any],
            session.execute(
                update(LigneCarte)
                .where(LigneCarte.id == ligne.id, LigneCarte.revision == ligne.revision)
                .values(revision=ligne.revision + 1, **valeurs)
                .execution_options(synchronize_session=False)
            ),
        )
        if resultat.rowcount != 1:
            raise ConflitConcurrent(f"La carte {ligne.id} a changé entre-temps : relire.")
        vers = valeurs.get("etat")
        if vers is not None and vers != ligne.etat:
            self._journaliser(session, ligne.id, ligne.etat, vers)
        return self._ligne(session, ligne.id)

    def _journaliser(self, session: Session, id_carte: str, de: str | None, vers: str) -> None:
        """Garde la trace du changement d'état, pour le flux cumulé par état (ADR 0048)."""
        session.add(TransitionCarte(carte_id=id_carte, de=de, vers=vers, le=self._horloge()))

    def _bail_valide(self, ligne: LigneCarte, agent: str) -> bool:
        return (
            ligne.verrou_agent == agent
            and ligne.verrou_echeance is not None
            and ligne.verrou_echeance > self._horloge()
        )

    def _exiger_verrou(self, ligne: LigneCarte, acteur: Acteur, agent: str | None) -> None:
        if acteur is not Acteur.AGENT:
            return
        if agent is None:
            raise ErreurPermanente("Une action d'agent doit nommer l'agent.")
        if not self._bail_valide(ligne, agent):
            raise ConflitConcurrent(f"{agent} ne tient pas le verrou de la carte {ligne.id}.")

    @staticmethod
    def _libre_pour(agent: str | None, a: datetime) -> Any:
        """Carte sans bail valide, ou dont le bail appartient déjà à ``agent``."""
        conditions = [
            LigneCarte.verrou_agent.is_(None),
            LigneCarte.verrou_echeance.is_(None),
            LigneCarte.verrou_echeance <= a,
        ]
        if agent is not None:
            conditions.append(LigneCarte.verrou_agent == agent)
        return or_(*conditions)

    @staticmethod
    def _id_projet(session: Session, nom: str) -> str:
        id_projet = session.scalar(select(Projet.id).where(Projet.nom == nom))
        if id_projet is None:
            projet = Projet(nom=nom)
            session.add(projet)
            session.flush()
            id_projet = projet.id
        return id_projet

    # --- Opérations -----------------------------------------------------------------------

    def _creer(self, session: Session, carte: Carte) -> str:
        if carte.etat is not EtatCarte.A_FAIRE:
            raise TransitionInterdite("Une carte naît « À faire ».")
        if carte.parent is not None:
            self._ligne(session, carte.parent)
        if carte.epopee is not None:
            self._ligne_epopee(session, carte.epopee)
        rang = session.scalar(select(func.coalesce(func.max(LigneCarte.rang), -1)))
        ligne = LigneCarte(
            id=carte.id or nouvel_ulid(),
            projet_id=self._id_projet(session, carte.projet),
            parent_id=carte.parent,
            epopee_id=carte.epopee,
            titre=carte.titre,
            description=carte.description,
            priorite=carte.priorite,
            etat=EtatCarte.A_FAIRE.value,
            niveau=carte.niveau,
            budget=carte.budget,
            echeance=carte.echeance,
            criteres=list(carte.criteres),
            mode_validation=(
                carte.mode_validation or mode_par_defaut(carte.niveau, self._modes)
            ).value,
            auteur=carte.auteur,
            demande=carte.demande,
            agent=carte.agent,
            rang=int(rang or 0) + 1,
        )
        session.add(ligne)
        session.flush()
        self._journaliser(session, ligne.id, None, ligne.etat)
        for requise in dict.fromkeys(carte.dependances):
            self._ajouter_dependance(session, ligne.id, requise)
        return ligne.id

    def _eligible(self, session: Session, agent: str, projet: str | None) -> bool:
        return session.scalar(self._requete_prochaine(agent, self._horloge(), projet)) is not None

    def _consigner(self, session: Session, carte: Carte, agent: str) -> str:
        if carte.etat not in _ETATS_CONSIGNABLES:
            raise TransitionInterdite(
                "Une carte consignée naît « Terminé » (rapport) ou « Bloqué » (proposition)."
            )
        if carte.dependances:
            raise TransitionInterdite("Une carte consignée ne prend pas de dépendance.")
        id_carte = self._creer(
            session, carte.model_copy(update={"etat": EtatCarte.A_FAIRE, "auteur": agent})
        )
        ligne = self._ligne(session, id_carte)
        self._ecrire(session, ligne, etat=carte.etat.value, motif=carte.motif)
        return id_carte

    def _lire(self, session: Session, id_carte: str) -> Carte:
        return self._modele(session, self._ligne(session, id_carte))

    def _lister(self, session: Session, projet: str | None, etat: EtatCarte | None) -> list[Carte]:
        requete = select(LigneCarte).order_by(LigneCarte.priorite, LigneCarte.rang, LigneCarte.id)
        if projet is not None:
            requete = requete.join(Projet, Projet.id == LigneCarte.projet_id).where(
                Projet.nom == projet
            )
        if etat is not None:
            requete = requete.where(LigneCarte.etat == etat.value)
        return self._modeles(session, list(session.scalars(requete)))

    def _modifier(
        self, session: Session, id_carte: str, champs: dict[str, Any], acteur: Acteur,
        agent: str | None,
    ) -> Carte:  # fmt: skip
        inconnus = set(champs) - CHAMPS_MODIFIABLES
        if inconnus:
            raise ErreurPermanente(f"Champs non modifiables : {', '.join(sorted(inconnus))}.")
        ligne = self._ligne(session, id_carte)
        if EtatCarte(ligne.etat) in ETATS_FINAUX:
            raise TransitionInterdite("Une carte terminée ou annulée ne se modifie plus.")
        self._exiger_verrou(ligne, acteur, agent)
        # Validation par le modèle Pydantic (priorité 1 à 5, types…).
        actuelle = self._modele(session, ligne).model_dump()
        valide = Carte.model_validate({**actuelle, **champs})
        valeurs = {nom: getattr(valide, nom) for nom in champs}
        if "epopee" in valeurs:
            if valeurs["epopee"] is not None:
                self._ligne_epopee(session, valeurs["epopee"])
            valeurs["epopee_id"] = valeurs.pop("epopee")
        if "mode_validation" in valeurs:
            mode = valeurs["mode_validation"] or mode_par_defaut(valide.niveau, self._modes)
            valeurs["mode_validation"] = ModeValidation(mode).value
        return self._modele(session, self._ecrire(session, ligne, **valeurs))

    def _reordonner(self, session: Session, ids_cartes: list[str]) -> None:
        if len(set(ids_cartes)) != len(ids_cartes):
            raise ErreurPermanente("Une carte apparaît deux fois dans le nouvel ordre.")
        for rang, id_carte in enumerate(ids_cartes):
            ligne = self._ligne(session, id_carte)
            if ligne.rang != rang:
                self._ecrire(session, ligne, rang=rang)

    def _ajouter_dependance(self, session: Session, id_carte: str, id_requise: str) -> None:
        ligne = self._ligne(session, id_carte)
        requise = self._ligne(session, id_requise)
        etat = EtatCarte(ligne.etat)
        if etat in ETATS_FINAUX:
            raise TransitionInterdite("Une carte terminée ou annulée ne prend plus de dépendance.")
        if (
            etat not in {EtatCarte.A_FAIRE, EtatCarte.BLOQUE}
            and EtatCarte(requise.etat) is not EtatCarte.TERMINE
        ):
            raise TransitionInterdite(
                "La carte a déjà démarré : elle ne peut plus attendre une carte non terminée."
            )
        aretes: dict[str, list[str]] = {}
        for carte_id, requise_id in session.execute(
            select(Dependance.carte_id, Dependance.carte_requise_id)
        ):
            aretes.setdefault(carte_id, []).append(requise_id)
        if id_requise in aretes.get(id_carte, ()):
            return
        if cree_un_cycle(aretes, id_carte, id_requise):
            raise DependanceCyclique(
                f"« {ligne.titre} » ne peut pas attendre « {requise.titre} » : "
                "cela fermerait un cycle."
            )
        session.add(Dependance(carte_id=id_carte, carte_requise_id=id_requise))
        session.flush()
        self._ecrire(session, ligne)

    def _retirer_dependance(self, session: Session, id_carte: str, id_requise: str) -> None:
        ligne = self._ligne(session, id_carte)
        arete = session.scalar(
            select(Dependance).where(
                Dependance.carte_id == id_carte, Dependance.carte_requise_id == id_requise
            )
        )
        if arete is None:
            return
        session.delete(arete)
        session.flush()
        self._ecrire(session, ligne)

    def _transitionner(
        self, session: Session, id_carte: str, vers: EtatCarte, acteur: Acteur,
        agent: str | None, motif: str | None,
    ) -> Carte:  # fmt: skip
        ligne = self._ligne(session, id_carte)
        verifier_transition_generique(EtatCarte(ligne.etat), vers, acteur)
        self._exiger_verrou(ligne, acteur, agent)
        valeurs: dict[str, Any] = {"etat": vers.value}
        if motif is not None:
            valeurs["motif"] = motif
        if vers in _LIBERENT_LE_VERROU:
            valeurs |= {"verrou_agent": None, "verrou_echeance": None}
        if EtatCarte(ligne.etat) is EtatCarte.BLOQUE and vers is EtatCarte.A_FAIRE:
            # Le propriétaire est intervenu : la carte repart avec un crédit d'escalades neuf.
            valeurs["nb_escalades"] = 0
        return self._modele(session, self._ecrire(session, ligne, **valeurs))

    def _requete_prochaine(self, agent: str, a: datetime, projet: str | None) -> Any:
        """Carte que ``prendre_prochaine`` prendrait à l'instant ``a`` (requête seule)."""
        requise = aliased(LigneCarte)
        dependances_terminees = ~exists(
            select(Dependance.id)
            .join(requise, requise.id == Dependance.carte_requise_id)
            .where(
                Dependance.carte_id == LigneCarte.id,
                requise.etat != EtatCarte.TERMINE.value,
            )
        )
        actifs = [e.value for e in ETATS_ACTIFS]
        requete = (
            select(LigneCarte)
            .where(
                or_(LigneCarte.agent.is_(None), LigneCarte.agent == agent),
                or_(
                    # Reprise : seulement si plus personne ne tient la carte, pas même cet
                    # agent (sinon il reprendrait sans fin la carte qu'il traite déjà).
                    LigneCarte.etat.in_(actifs) & self._libre_pour(None, a),
                    (LigneCarte.etat == EtatCarte.A_FAIRE.value)
                    & self._libre_pour(agent, a)
                    & dependances_terminees
                    & ~self._epopee_en_attente(),
                ),
            )
            # Reprise d'abord (bail expiré), puis priorité, échéance la plus proche (les
            # cartes sans échéance après), rang et ancienneté (EF-PLA-03). Le budget
            # disponible est vérifié par la boucle avant de démarrer (EF-BUD-03, 04).
            .order_by(
                case((LigneCarte.etat.in_(actifs), 0), else_=1),
                LigneCarte.priorite,
                case((LigneCarte.echeance.is_(None), 1), else_=0),
                LigneCarte.echeance,
                LigneCarte.rang,
                LigneCarte.id,
            )
            .limit(1)
        )
        if projet is not None:
            requete = requete.join(Projet, Projet.id == LigneCarte.projet_id).where(
                Projet.nom == projet
            )
        return requete

    @staticmethod
    def _epopee_en_attente() -> Any:
        """Vrai si l'épopée de la carte requiert une épopée non terminée (ADR 0093).

        Une épopée est terminée quand elle a au moins une carte non annulée et que toutes
        ses cartes non annulées sont terminées.
        """
        comptee = aliased(LigneCarte)
        restante = aliased(LigneCarte)
        annule, termine = EtatCarte.ANNULE.value, EtatCarte.TERMINE.value
        sans_carte = ~exists(
            select(comptee.id).where(
                comptee.epopee_id == EpopeeDependance.epopee_requise_id, comptee.etat != annule
            )
        )
        inachevee = exists(
            select(restante.id).where(
                restante.epopee_id == EpopeeDependance.epopee_requise_id,
                restante.etat.notin_([annule, termine]),
            )
        )
        return exists(
            select(EpopeeDependance.id).where(
                EpopeeDependance.epopee_id == LigneCarte.epopee_id, or_(sans_carte, inachevee)
            )
        )

    def _prendre_prochaine(
        self, session: Session, agent: str, bail_s: int, projet: str | None
    ) -> Carte | None:
        a = self._horloge()
        ligne = session.scalar(self._requete_prochaine(agent, a, projet))
        if ligne is None:
            return None
        valeurs: dict[str, Any] = {
            "verrou_agent": agent,
            "verrou_echeance": a + timedelta(seconds=bail_s),
            "agent": ligne.agent or agent,
        }
        if EtatCarte(ligne.etat) is EtatCarte.A_FAIRE:
            verifier_transition(EtatCarte.A_FAIRE, EtatCarte.EN_COURS, Acteur.AGENT)
            valeurs["etat"] = EtatCarte.EN_COURS.value
        return self._modele(session, self._ecrire(session, ligne, **valeurs))

    def _conclure_validation(
        self, session: Session, id_carte: str, agent: str, valide: bool, motif: str
    ) -> Carte:
        ligne = self._ligne(session, id_carte)
        depart = EtatCarte(ligne.etat)
        if depart is not EtatCarte.EN_VALIDATION:
            raise TransitionInterdite("Seule une carte « En validation » reçoit un verdict.")
        self._exiger_verrou(ligne, Acteur.AGENT, agent)
        valeurs: dict[str, Any] = {"motif": motif or None}
        if valide:
            vers = EtatCarte.TERMINE
        else:
            vers, escalades = apres_echec_validation(ligne.nb_escalades, self._plafond)
            valeurs["nb_escalades"] = escalades
            if vers is EtatCarte.BLOQUE:
                valeurs["motif"] = f"Escalades épuisées ({self._plafond}). {motif}".strip()
            else:
                valeurs["niveau"] = niveau_superieur(self._niveaux, ligne.niveau)
        verifier_transition(depart, vers, Acteur.AGENT)
        valeurs["etat"] = vers.value
        if vers in _LIBERENT_LE_VERROU:
            valeurs |= {"verrou_agent": None, "verrou_echeance": None}
        return self._modele(session, self._ecrire(session, ligne, **valeurs))

    def _verrouiller(self, session: Session, id_carte: str, agent: str, bail_s: int) -> bool:
        a = self._horloge()
        resultat = cast(
            CursorResult[Any],
            session.execute(
                update(LigneCarte)
                .where(
                    LigneCarte.id == id_carte,
                    LigneCarte.etat.not_in([e.value for e in ETATS_FINAUX]),
                    self._libre_pour(agent, a),
                )
                .values(
                    verrou_agent=agent,
                    verrou_echeance=a + timedelta(seconds=bail_s),
                    revision=LigneCarte.revision + 1,
                )
                .execution_options(synchronize_session=False)
            ),
        )
        if resultat.rowcount == 1:
            return True
        self._ligne(session, id_carte)  # Carte absente : CarteIntrouvable.
        return False

    def _liberer(self, session: Session, id_carte: str, agent: str) -> None:
        self._ligne(session, id_carte)
        session.execute(
            update(LigneCarte)
            .where(LigneCarte.id == id_carte, LigneCarte.verrou_agent == agent)
            .values(verrou_agent=None, verrou_echeance=None, revision=LigneCarte.revision + 1)
            .execution_options(synchronize_session=False)
        )

    # --- Épopées ------------------------------------------------------------------------------

    @staticmethod
    def _ligne_epopee(session: Session, id_epopee: str) -> Epopee:
        ligne = session.get(Epopee, id_epopee, populate_existing=True)
        if ligne is None:
            raise ErreurPermanente(f"Épopée introuvable : {id_epopee}")
        return ligne

    def _modeles_epopees(self, session: Session, lignes: Sequence[Epopee]) -> list[ModeleEpopee]:
        ids = [ligne.id for ligne in lignes]
        noms = dict(session.execute(select(Projet.id, Projet.nom)).all())
        deps: dict[str, list[str]] = {i: [] for i in ids}
        for epopee_id, requise in session.execute(
            select(EpopeeDependance.epopee_id, EpopeeDependance.epopee_requise_id)
            .where(EpopeeDependance.epopee_id.in_(ids))
            .order_by(EpopeeDependance.epopee_requise_id)
        ):
            deps[epopee_id].append(requise)
        etats: dict[str, list[EtatCarte]] = {i: [] for i in ids}
        for rattachee, etat in session.execute(
            select(LigneCarte.epopee_id, LigneCarte.etat).where(LigneCarte.epopee_id.in_(ids))
        ):
            if rattachee is not None:
                etats[rattachee].append(EtatCarte(etat))
        modeles = []
        for ligne in lignes:
            statut, terminees, total = statut_epopee(etats[ligne.id])
            modeles.append(
                ModeleEpopee(
                    id=ligne.id, projet=noms[ligne.projet_id], titre=ligne.titre,
                    description=ligne.description, dependances=deps[ligne.id], statut=statut,
                    terminees=terminees, total=total,
                )
            )  # fmt: skip
        return modeles

    def _creer_epopee(self, session: Session, epopee: ModeleEpopee) -> str:
        titre = epopee.titre.strip()
        if not titre:
            raise ErreurPermanente("Une épopée a un titre.")
        ligne = Epopee(
            id=epopee.id or nouvel_ulid(),
            projet_id=self._id_projet(session, epopee.projet),
            titre=titre[:500],
            description=epopee.description,
        )
        session.add(ligne)
        session.flush()
        for requise in dict.fromkeys(epopee.dependances):
            self._ajouter_dependance_epopee(session, ligne.id, requise)
        return ligne.id

    def _lire_epopee(self, session: Session, id_epopee: str) -> ModeleEpopee:
        return self._modeles_epopees(session, [self._ligne_epopee(session, id_epopee)])[0]

    def _lister_epopees(self, session: Session, projet: str | None) -> list[ModeleEpopee]:
        requete = select(Epopee).order_by(Epopee.cree_le, Epopee.id)
        if projet is not None:
            requete = requete.join(Projet, Projet.id == Epopee.projet_id).where(
                Projet.nom == projet
            )
        return self._modeles_epopees(session, list(session.scalars(requete)))

    def _ajouter_dependance_epopee(self, session: Session, id_epopee: str, id_requise: str) -> None:
        ligne = self._ligne_epopee(session, id_epopee)
        requise = self._ligne_epopee(session, id_requise)
        aretes: dict[str, list[str]] = {}
        for epopee_id, requise_id in session.execute(
            select(EpopeeDependance.epopee_id, EpopeeDependance.epopee_requise_id)
        ):
            aretes.setdefault(epopee_id, []).append(requise_id)
        if id_requise in aretes.get(id_epopee, ()):
            return
        if cree_un_cycle(aretes, id_epopee, id_requise):
            raise DependanceCyclique(
                f"L'épopée « {ligne.titre} » ne peut pas attendre « {requise.titre} » : "
                "cela fermerait un cycle."
            )
        session.add(EpopeeDependance(epopee_id=id_epopee, epopee_requise_id=id_requise))
        session.flush()

    def _retirer_dependance_epopee(self, session: Session, id_epopee: str, id_requise: str) -> None:
        arete = session.scalar(
            select(EpopeeDependance).where(
                EpopeeDependance.epopee_id == id_epopee,
                EpopeeDependance.epopee_requise_id == id_requise,
            )
        )
        if arete is not None:
            session.delete(arete)
            session.flush()
