"""Bible de projet sur SQLite : implémentation par défaut du contrat ``Bible`` (EF-BIB).

Toutes les décisions et toutes les actions à effet externe d'un projet, plus les notes du
propriétaire. Rien n'est effacé : remplacer une décision la marque « remplacée » avec un lien
vers la nouvelle (EF-BIB-04) ; annuler la marque « annulée » et consigne une note
(EF-BIB-06). Une action porte sa clé d'idempotence : la consigner deux fois ne la duplique
pas.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import ClassVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from estran.core.masquage import Masqueur
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import EntreeBible, NatureEntreeBible, StatutEntreeBible
from estran.modules.memoire._base import MagasinSQL, pertinence_texte
from estran.persistance.schema.agent import EntreeBible as Ligne
from estran.persistance.schema.socle import maintenant

__all__ = ["BibleSQLite", "markdown_bible"]

N = NatureEntreeBible
S = StatutEntreeBible
#: Motifs de clés seulement : les paramètres arrivent déjà masqués du journal d'actions.
_MASQUEUR = Masqueur()


def _modele(ligne: Ligne) -> EntreeBible:
    return EntreeBible(
        id=ligne.id,
        projet=ligne.projet,
        nature=N(ligne.nature),
        date=ligne.date,
        carte=ligne.carte_id,
        boucle=ligne.boucle_id,
        enonce=ligne.enonce,
        alternatives=list(ligne.alternatives),
        justification=ligne.justification,
        auteur=ligne.auteur,
        statut=S(ligne.statut),
        remplacee_par=ligne.remplacee_par,
        cible=ligne.cible,
        details=dict(ligne.details),
    )


class BibleSQLite(MagasinSQL):
    """Bibles des projets d'un agent, dans son ``agent.db``."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Bible": "0.2.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        super().__init__(chemin, horloge=horloge)

    async def ajouter(self, entree: EntreeBible) -> EntreeBible:
        return await self._executer(self._ajouter, entree)

    async def lire(self, id_entree: str) -> EntreeBible | None:
        return await self._executer(self._lire, id_entree)

    async def remplacer(self, id_entree: str, nouvelle: EntreeBible) -> EntreeBible:
        return await self._executer(self._remplacer, id_entree, nouvelle)

    async def annoter(self, id_entree: str, note: str, auteur: str) -> EntreeBible:
        return await self._executer(self._annoter, id_entree, note, auteur, False)

    async def annuler(self, id_entree: str, motif: str, auteur: str) -> EntreeBible:
        return await self._executer(self._annoter, id_entree, motif, auteur, True)

    async def lister(
        self,
        projet: str,
        nature: NatureEntreeBible | None = None,
        statut: StatutEntreeBible | None = None,
        limite: int = 1000,
    ) -> list[EntreeBible]:
        return await self._executer(self._lister, projet, nature, statut, limite)

    async def chercher(
        self, projet: str, requete: str, actives_seulement: bool = True, k: int = 10
    ) -> list[EntreeBible]:
        statut = S.ACTIVE if actives_seulement else None
        entrees = await self.lister(projet, statut=statut, limite=5000)
        notes = [(pertinence_texte(requete, _texte(e)), i) for i, e in enumerate(entrees)]
        notes = [(score, i) for score, i in notes if score >= 0.15]
        notes.sort(key=lambda p: (-p[0], -p[1]))  # à égalité, la plus récente d'abord
        return [entrees[i] for _, i in notes[:k]]

    async def exporter_markdown(self, projet: str) -> str:
        return markdown_bible(projet, await self.lister(projet, limite=1_000_000))

    # --- Opérations -----------------------------------------------------------------------

    @staticmethod
    def _ligne(session: Session, id_entree: str) -> Ligne:
        ligne = session.get(Ligne, id_entree)
        if ligne is None:
            raise ErreurPermanente(f"Entrée de bible introuvable : {id_entree}")
        return ligne

    def _ajouter(self, session: Session, e: EntreeBible) -> EntreeBible:
        cle = e.details.get("cle") if e.nature is N.ACTION else None
        if cle:
            connue = session.scalar(select(Ligne).where(Ligne.cle == cle))
            if connue is not None:
                return _modele(connue)
        details = dict(e.details)
        if "parametres" in details:
            details["parametres"] = _MASQUEUR.valeur(details["parametres"])
        ligne = Ligne(
            projet=e.projet,
            nature=e.nature.value,
            date=e.date or self._horloge(),
            carte_id=e.carte,
            boucle_id=e.boucle,
            enonce=e.enonce,
            alternatives=list(e.alternatives),
            justification=e.justification,
            auteur=e.auteur,
            statut=e.statut.value,
            remplacee_par=e.remplacee_par,
            cible=e.cible,
            details=details,
            cle=cle or None,
        )
        session.add(ligne)
        session.flush()
        return _modele(ligne)

    def _lire(self, session: Session, id_entree: str) -> EntreeBible | None:
        ligne = session.get(Ligne, id_entree)
        return None if ligne is None else _modele(ligne)

    def _remplacer(self, session: Session, id_entree: str, nouvelle: EntreeBible) -> EntreeBible:
        ancienne = self._ligne(session, id_entree)
        if ancienne.statut != S.ACTIVE.value:
            raise ErreurPermanente(f"L'entrée {id_entree} n'est plus active ({ancienne.statut}).")
        if nouvelle.projet != ancienne.projet:
            raise ErreurPermanente("Une décision ne remplace qu'une décision du même projet.")
        creee = self._ajouter(session, nouvelle.model_copy(update={"cible": id_entree}))
        ancienne.statut, ancienne.remplacee_par = S.REMPLACEE.value, creee.id
        session.flush()
        return creee

    def _annoter(
        self, session: Session, id_entree: str, texte: str, auteur: str, annuler: bool
    ) -> EntreeBible:
        cible = self._ligne(session, id_entree)
        note = self._ajouter(
            session,
            EntreeBible(
                projet=cible.projet,
                nature=N.NOTE,
                carte=cible.carte_id,
                enonce=("Annulation : " if annuler else "") + texte,
                auteur=auteur,
                cible=id_entree,
            ),
        )
        if annuler:
            cible.statut = S.ANNULEE.value
            session.flush()
        return note

    @staticmethod
    def _lister(
        session: Session,
        projet: str,
        nature: NatureEntreeBible | None,
        statut: StatutEntreeBible | None,
        limite: int,
    ) -> list[EntreeBible]:
        requete = select(Ligne).where(Ligne.projet == projet)
        if nature is not None:
            requete = requete.where(Ligne.nature == nature.value)
        if statut is not None:
            requete = requete.where(Ligne.statut == statut.value)
        requete = requete.order_by(Ligne.id).limit(limite)
        return [_modele(ligne) for ligne in session.scalars(requete)]


def _texte(e: EntreeBible) -> str:
    return " ".join([e.enonce, e.justification, *e.alternatives, str(e.details.get("outil", ""))])


def _date(e: EntreeBible) -> str:
    return e.date.strftime("%Y-%m-%d %H:%M UTC") if e.date else "?"


def markdown_bible(projet: str, entrees: list[EntreeBible]) -> str:
    """Bible lisible par un humain, stable pour Git (EF-BIB-05)."""
    notes: dict[str, list[EntreeBible]] = {}
    for e in entrees:
        if e.nature is N.NOTE and e.cible:
            notes.setdefault(e.cible, []).append(e)
    lignes = [f"# Bible du projet {projet}", ""]
    for titre, nature in (("Décisions", N.DECISION), ("Actions", N.ACTION)):
        choisies = [e for e in entrees if e.nature is nature]
        lignes += [f"## {titre}", ""]
        if not choisies:
            lignes += ["Aucune.", ""]
        for e in choisies:
            etat = {S.ACTIVE: "active", S.REMPLACEE: "remplacée", S.ANNULEE: "annulée"}[e.statut]
            lignes.append(f"### {_date(e)} · {e.enonce.splitlines()[0][:120]}")
            lignes.append("")
            lignes.append(f"- Identifiant : `{e.id}` · statut : {etat} · auteur : {e.auteur}")
            if e.carte:
                lignes.append(f"- Carte : `{e.carte}`")
            if e.remplacee_par:
                lignes.append(f"- Remplacée par : `{e.remplacee_par}`")
            if e.cible and nature is N.DECISION:
                lignes.append(f"- Remplace : `{e.cible}`")
            if "\n" in e.enonce:
                lignes += ["", e.enonce]
            if e.alternatives:
                lignes.append("- Alternatives écartées : " + " ; ".join(e.alternatives))
            if e.justification:
                lignes.append(f"- Justification : {e.justification}")
            if nature is N.ACTION:
                d = e.details
                lignes.append(
                    f"- Outil : `{d.get('outil', '?')}` · résultat : {d.get('statut', '?')}"
                )
                if d.get("parametres"):
                    parametres = json.dumps(d["parametres"], ensure_ascii=False, sort_keys=True)
                    lignes.append(f"- Paramètres : `{parametres}`")
                if d.get("approbation"):
                    lignes.append(f"- Approbation : {d['approbation']}")
            for n in notes.get(e.id, []):
                lignes.append(f"- Note du {_date(n)} ({n.auteur}) : {n.enonce}")
            lignes.append("")
    return "\n".join(lignes).rstrip() + "\n"
