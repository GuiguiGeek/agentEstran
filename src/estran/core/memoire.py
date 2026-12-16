"""Mémoire au service de la boucle : bloc projet injecté et outil de rappel (lot 2, ADR 0016).

- :class:`InjecteurContexte` fournit le **bloc projet** du contexte de chaque boucle
  (spécifications techniques 6.1) : décisions actives de la bible liées à la carte
  (EF-BIB-07), puis souvenirs des étages projet et transprojet les plus utiles, dans un
  budget de tokens paramétrable (EF-MEM-02). La priorité d'un souvenir combine sa
  pertinence, sa confiance et une décroissance exponentielle depuis son dernier usage
  (EF-MEM-06) ; un souvenir injecté compte comme utilisé. Une **leçon** opérationnelle ne
  décroît pas avec l'âge, mais les leçons ne prennent qu'une part plafonnée du budget
  (ADR 0088).
- :class:`OutilRappel` est l'outil ``rappel`` du modèle : recherche dans tous les étages,
  archive comprise, et dans la bible du projet (EF-MEM-03). Risque « lecture ».
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, ClassVar

from estran.core.config import ConfigMemoire
from estran.core.evenements import signaler
from estran.interfaces.stockage import Bible, Memoire
from estran.interfaces.types import (
    Carte,
    EntreeBible,
    EtageMemoire,
    NatureSouvenir,
    Souvenir,
    SouvenirTrouve,
    StatutEntreeBible,
)

__all__ = ["InjecteurContexte", "OutilRappel", "estimer_tokens", "priorite"]

#: Score donné aux préférences transprojet sans lien textuel avec la carte : elles restent
#: candidates, derrière les souvenirs pertinents.
SCORE_FOND_TRANSPROJET = 0.2


def estimer_tokens(texte: str) -> int:
    """Estimation prudente (≈ 3,5 caractères par token en français, arrondi au-dessus)."""
    return math.ceil(len(texte) / 3.5)


def _maintenant() -> datetime:
    return datetime.now(UTC)


def priorite(trouve: SouvenirTrouve, maintenant: datetime, demi_vie_jours: float) -> float:
    """Pertinence × confiance × décroissance depuis le dernier usage (ou la création).

    Une leçon (:attr:`NatureSouvenir.LECON`) ne décroît pas : une correction réutilisable
    reste aussi utile dans six mois qu'aujourd'hui (ADR 0088).
    """
    s = trouve.souvenir
    if s.nature is NatureSouvenir.LECON:
        decroissance = 1.0
    else:
        repere = s.dernier_usage or s.cree_le or maintenant
        age_jours = max(0.0, (maintenant - repere).total_seconds() / 86400)
        decroissance = float(0.5 ** (age_jours / demi_vie_jours))
    # Un peu d'usage passé protège d'un oubli trop rapide.
    bonus_usage = 1 + 0.1 * min(s.usages, 10)
    return float(trouve.score * (0.5 + 0.5 * s.confiance) * decroissance * bonus_usage)


def _ligne_decision(e: EntreeBible) -> str:
    texte = f"- [{e.id}] {e.enonce}"
    if e.justification:
        texte += f" (justification : {e.justification})"
    return texte


def _ligne_souvenir(s: Souvenir) -> str:
    portee = "transprojet" if s.etage is EtageMemoire.TRANSPROJET else "projet"
    if s.nature is NatureSouvenir.LECON:
        portee += ", leçon"
    return f"- [{s.id}] ({portee}, confiance {s.confiance:.1f}) {s.contenu}"


class InjecteurContexte:
    """Bloc projet du contexte ; s'utilise comme ``contexte_projet`` de la boucle."""

    def __init__(
        self,
        memoire: Memoire,
        bible: Bible | None = None,
        config: ConfigMemoire | None = None,
        *,
        compter: Callable[[str], int] = estimer_tokens,
        horloge: Callable[[], datetime] = _maintenant,
    ) -> None:
        self._memoire = memoire
        self._bible = bible
        self.config = config or ConfigMemoire()
        self._compter = compter
        self._horloge = horloge

    async def __call__(self, carte: Carte) -> str | None:
        budget = self.config.budget_injection_tokens
        if budget <= 0:
            return None
        requete = f"{carte.titre}\n{carte.description}\n" + "\n".join(carte.criteres)
        parties: list[str] = []
        utilise = 0

        decisions = await self._decisions(carte.projet, requete)
        if decisions:
            entete = "Décisions actives du projet (à respecter, ou à remplacer explicitement) :"
            lignes = [entete]
            for e in decisions:
                ligne = _ligne_decision(e)
                cout = self._compter(ligne)
                if utilise + cout > budget:
                    break
                lignes.append(ligne)
                utilise += cout
            if len(lignes) > 1:
                parties.append("\n".join(lignes))

        injectes: list[str] = []
        lecons = 0
        # Les leçons ne décroissent pas : sans plafond, elles finiraient par occuper tout le
        # budget et chasser les faits récents (ADR 0088).
        plafond_lecons = int(budget * self.config.part_lecons_max)
        utilise_lecons = 0
        candidats = await self._souvenirs(carte.projet, requete)
        if candidats:
            lignes = ["Mémoire utile (souvenirs d'autres boucles ; à vérifier si douteux) :"]
            for s in candidats:
                ligne = _ligne_souvenir(s)
                cout = self._compter(ligne)
                if utilise + cout > budget:
                    continue  # un souvenir plus court peut encore tenir
                lecon = s.nature is NatureSouvenir.LECON
                if lecon and utilise_lecons + cout > plafond_lecons:
                    continue
                lignes.append(ligne)
                injectes.append(s.id)
                utilise += cout
                if lecon:
                    utilise_lecons += cout
                    lecons += 1
            if injectes:
                parties.append("\n".join(lignes))
                await self._memoire.noter_usage(injectes)

        signaler(
            "memoire.injection", projet=carte.projet, decisions=len(decisions),
            souvenirs=len(injectes), lecons=lecons, tokens=utilise,
        )  # fmt: skip
        return "\n\n".join(parties) or None

    async def _decisions(self, projet: str, requete: str) -> list[EntreeBible]:
        if self._bible is None or self.config.decisions_injectees_max == 0:
            return []
        n = self.config.decisions_injectees_max
        trouvees = await self._bible.chercher(projet, requete, actives_seulement=True, k=n)
        if len(trouvees) < n:
            # Compléter avec les décisions actives les plus récentes du projet.
            recentes = await self._bible.lister(
                projet, statut=StatutEntreeBible.ACTIVE, limite=100_000
            )
            vues = {e.id for e in trouvees}
            for e in reversed(recentes):
                if len(trouvees) >= n:
                    break
                if e.id not in vues and e.nature.value == "decision":
                    trouvees.append(e)
        return [e for e in trouvees if e.nature.value == "decision"]

    async def _souvenirs(self, projet: str, requete: str) -> list[Souvenir]:
        etages = (EtageMemoire.PROJET, EtageMemoire.TRANSPROJET)
        trouves = {
            t.souvenir.id: t
            for t in await self._memoire.chercher(requete, etages=etages, projet=projet, k=50)
        }
        for s in await self._memoire.lister(EtageMemoire.TRANSPROJET, limite=200):
            trouves.setdefault(s.id, SouvenirTrouve(souvenir=s, score=SCORE_FOND_TRANSPROJET))
        maintenant = self._horloge()
        ordre = sorted(
            trouves.values(),
            key=lambda t: priorite(t, maintenant, self.config.demi_vie_jours),
            reverse=True,
        )
        return [t.souvenir for t in ordre]


class OutilRappel:
    """Outil ``rappel`` : chercher dans la mémoire (tous étages) et la bible (EF-MEM-03)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Outil": "0.1.0"}

    def __init__(self, memoire: Memoire, bible: Bible | None = None, k: int = 8) -> None:
        self._memoire = memoire
        self._bible = bible
        self._k = k

    def decrire(self) -> dict[str, Any]:
        return {
            "nom": "rappel",
            "description": (
                "Cherche dans ta mémoire durable : souvenirs du projet, préférences et "
                "savoir-faire transprojet, archive (contenus retirés du contexte par la "
                "compaction, résultats d'outils anciens) et décisions de la bible du projet. "
                "Utilise-le avant de redemander une information ou de trancher un point déjà "
                "décidé. Une référence d'archive [archive:…] se rappelle par son identifiant."
            ),
            "parametres": {
                "type": "object",
                "properties": {
                    "requete": {"type": "string", "description": "Mots-clés ou question."},
                    "etage": {
                        "type": "string",
                        "enum": ["tous", "projet", "transprojet", "archive", "bible"],
                        "description": "Restreindre la recherche (par défaut : tous).",
                    },
                    "identifiant": {
                        "type": "string",
                        "description": "Lire une entrée précise par son identifiant.",
                    },
                },
            },
            "categories": ["lecture"],
            "plateformes": ["*"],
        }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        projet = contexte.get("projet")
        identifiant = str(parametres.get("identifiant") or "").strip()
        if identifiant.startswith("archive:"):
            identifiant = identifiant[len("archive:") :]
        if identifiant:
            return await self._lire(identifiant, projet)
        requete = str(parametres.get("requete") or "").strip()
        if not requete:
            return "Erreur : donne une requête ou un identifiant."
        etage = str(parametres.get("etage") or "tous")
        if etage not in ("tous", "bible", *(e.value for e in EtageMemoire)):
            return f"Erreur : étage inconnu « {etage} »."
        sorties: list[str] = []
        if etage != "bible":
            etages: Sequence[EtageMemoire] | None = (
                None if etage == "tous" else [EtageMemoire(etage)]
            )
            trouves = await self._memoire.chercher(requete, etages=etages, projet=projet, k=self._k)
            for t in trouves:
                s = t.souvenir
                extrait = s.contenu if len(s.contenu) <= 600 else s.contenu[:600] + " […]"
                genre = ", leçon" if s.nature is NatureSouvenir.LECON else ""
                sorties.append(f"[{s.id}] ({s.etage.value}{genre}, score {t.score:.2f}) {extrait}")
            await self._memoire.noter_usage([t.souvenir.id for t in trouves])
        if etage in ("tous", "bible") and self._bible is not None and projet:
            entrees = await self._bible.chercher(
                projet, requete, actives_seulement=False, k=self._k
            )
            for e in entrees:
                sorties.append(f"[{e.id}] (bible, {e.nature.value}, {e.statut.value}) {e.enonce}")
        return "\n".join(sorties) or "Aucun souvenir ne correspond."

    async def _lire(self, identifiant: str, projet: str | None) -> str:
        s = await self._memoire.lire(identifiant)
        if s is not None and (s.projet in (None, projet) or projet is None):
            await self._memoire.noter_usage([s.id])
            return f"[{s.id}] ({s.etage.value}, {s.statut.value}) {s.contenu}"
        if self._bible is not None:
            e = await self._bible.lire(identifiant)
            if e is not None and (projet is None or e.projet == projet):
                return f"[{e.id}] (bible, {e.nature.value}, {e.statut.value}) {e.enonce}"
        return f"Aucune entrée « {identifiant} »."
