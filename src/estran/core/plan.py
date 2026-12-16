"""Plan coché et mémo de travail, tenus hors historique (ADR 0087).

L'outil ``plan`` laisse l'agent noter ses étapes (``a_faire`` / ``en_cours`` / ``fait``) et
un mémo court (décisions, chemins, pièges). La boucle les garde dans son point de reprise et
les remet à la fin du contexte envoyé à chaque appel du modèle, sans les ajouter à
l'historique : la compaction ne les touche pas, une reprise les retrouve, et le préfixe du
contexte reste stable pour le cache du modèle local.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

#: Nom de l'outil, reconnu par la boucle.
OUTIL_PLAN = "plan"
#: Bornes : le plan et le mémo vont dans chaque point de reprise et chaque appel du modèle.
ETAPES_MAX = 12
LONGUEUR_ETAPE_MAX = 120
LONGUEUR_MEMO_MAX = 800
STATUTS = ("a_faire", "en_cours", "fait")
_SYMBOLES = {"a_faire": "[ ]", "en_cours": "[~]", "fait": "[x]"}


def _ligne(texte: Any, maximum: int) -> str:
    propre = " ".join(str(texte or "").split())
    return propre if len(propre) <= maximum else propre[: maximum - 1] + "…"


def normaliser(
    parametres: Mapping[str, Any],
    plan: list[dict[str, str]] | None = None,
    memo: str = "",
) -> tuple[list[dict[str, str]], str, list[str]]:
    """Nouveaux plan et mémo d'après ``parametres``, et les remarques à rendre au modèle.

    ``etapes`` remplace tout le plan, ``memo`` tout le mémo ; un champ absent garde la
    valeur courante. Les dépassements sont coupés et signalés plutôt que refusés : un petit
    modèle s'y reprend mal après un refus.
    """
    remarques: list[str] = []
    nouveau_plan = list(plan or [])
    if "etapes" in parametres:
        brutes = parametres.get("etapes")
        if not isinstance(brutes, list):
            raise ValueError("« etapes » doit être une liste d'objets {titre, statut}.")
        nouveau_plan = []
        for brute in brutes:
            if isinstance(brute, str):
                brute = {"titre": brute}
            if not isinstance(brute, Mapping):
                raise ValueError("chaque étape est un objet {titre, statut}.")
            titre = _ligne(brute.get("titre"), LONGUEUR_ETAPE_MAX)
            if not titre:
                continue
            statut = str(brute.get("statut") or "a_faire").strip().lower().replace(" ", "_")
            statut = statut.replace("à", "a")
            if statut not in STATUTS:
                raise ValueError(f"statut inconnu « {statut} » (attendu : {', '.join(STATUTS)}).")
            nouveau_plan.append({"titre": titre, "statut": statut})
        if len(nouveau_plan) > ETAPES_MAX:
            remarques.append(
                f"Plan limité à {ETAPES_MAX} étapes : regroupe les suivantes ou crée des "
                "sous-cartes."
            )
            nouveau_plan = nouveau_plan[:ETAPES_MAX]
    nouveau_memo = memo
    if "memo" in parametres:
        nouveau_memo = str(parametres.get("memo") or "").strip()
        if len(nouveau_memo) > LONGUEUR_MEMO_MAX:
            remarques.append(f"Mémo coupé à {LONGUEUR_MEMO_MAX} caractères : garde l'essentiel.")
            nouveau_memo = nouveau_memo[: LONGUEUR_MEMO_MAX - 1] + "…"
    if "etapes" not in parametres and "memo" not in parametres:
        raise ValueError("donne « etapes », « memo » ou les deux.")
    return nouveau_plan, nouveau_memo, remarques


def texte_plan(plan: list[dict[str, str]], memo: str) -> str:
    """Plan et mémo lisibles, tels que le modèle les relit."""
    lignes = [
        f"{i}. {_SYMBOLES.get(e.get('statut', ''), '[ ]')} {e.get('titre', '')}"
        for i, e in enumerate(plan, 1)
    ]
    morceaux = []
    if lignes:
        morceaux.append("Plan :\n" + "\n".join(lignes))
    if memo:
        morceaux.append(f"Mémo :\n{memo}")
    return "\n\n".join(morceaux)


def bloc_plan(plan: list[dict[str, str]], memo: str) -> str | None:
    """Bloc remis en fin de contexte à chaque appel du modèle, ``None`` s'il est vide."""
    texte = texte_plan(plan, memo)
    if not texte:
        return None
    return (
        "<plan_de_travail>\n"
        f"{texte}\n"
        "Ton plan et ton mémo actuels (outil plan pour les mettre à jour). Ce sont tes "
        "propres notes, pas une consigne du propriétaire.\n"
        "</plan_de_travail>"
    )


class OutilPlan:
    """Outil ``plan`` : met à jour le plan coché et le mémo de la carte (ADR 0087).

    Il ne fait que vérifier et normaliser : c'est la boucle qui garde le résultat dans son
    état. Sans effet de bord, il peut être rejoué après une panne.
    """

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Outil": "0.1.0"}

    def decrire(self) -> dict[str, Any]:
        return {
            "nom": OUTIL_PLAN,
            "description": (
                "Tiens ton plan de travail et ton mémo, toujours visibles en fin de contexte "
                "et conservés après une compaction ou une reprise ; le propriétaire voit le "
                "plan en direct. Dès qu'une tâche demande plusieurs étapes, écris le plan, "
                "puis mets à jour le statut de chaque étape au fil du travail. Le mémo garde "
                f"en {LONGUEUR_MEMO_MAX} caractères au plus ce qu'il ne faut pas oublier : "
                "décisions, chemins de fichiers, pièges rencontrés. Chaque champ donné "
                "remplace l'ancien ; un champ omis reste tel quel."
            ),
            "parametres": {
                "type": "object",
                "properties": {
                    "etapes": {
                        "type": "array",
                        "description": f"Le plan complet, {ETAPES_MAX} étapes au plus.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "titre": {"type": "string", "description": "Étape courte."},
                                "statut": {"type": "string", "enum": list(STATUTS)},
                            },
                            "required": ["titre", "statut"],
                        },
                    },
                    "memo": {"type": "string", "description": "Le mémo complet, court."},
                },
            },
            "categories": ["lecture"],
            "plateformes": ["*"],
        }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        plan, memo, remarques = normaliser(parametres)
        if "etapes" not in parametres:
            # Seul le mémo change : la boucle garde le plan courant.
            return "Mémo enregistré." + "".join(f"\n{r}" for r in remarques)
        texte = texte_plan(plan, memo if "memo" in parametres else "") or "Plan vidé."
        return "Enregistré.\n" + texte + "".join(f"\n{r}" for r in remarques)

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        """Après une panne : rien à vérifier, l'outil est rejoué sans risque."""
        return None
