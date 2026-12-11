"""Compétences livrées avec Estran (ADR 0075).

Les fichiers Markdown de ``livrees/`` sont ajoutés au magasin au démarrage du superviseur,
partagés entre les agents, **seulement s'ils n'y sont pas encore** : une compétence modifiée
par le propriétaire (nouvelle version) n'est jamais écrasée.
"""

from __future__ import annotations

from importlib.resources import files

from estran.core.competences import lire_competence
from estran.interfaces.stockage import Competences
from estran.interfaces.types import Competence

__all__ = ["semer_competences_livrees", "textes_livres"]


def textes_livres() -> list[str]:
    dossier = files("estran.modules.competences") / "livrees"
    return [
        f.read_text(encoding="utf-8")
        for f in sorted(dossier.iterdir(), key=lambda f: f.name)
        if f.name.endswith(".md")
    ]


async def semer_competences_livrees(magasin: Competences) -> list[str]:
    """Ajoute les compétences livrées absentes ; rend les noms ajoutés."""
    ajoutees = []
    for texte in textes_livres():
        fichier = lire_competence(texte)
        if await magasin.lire(fichier.nom) is not None:
            continue
        await magasin.enregistrer(
            Competence(
                nom=fichier.nom, description=fichier.description, contenu=fichier.contenu,
                agent=None, partagee=True, origine="estran",
            )
        )  # fmt: skip
        ajoutees.append(fichier.nom)
    return ajoutees
