"""Lecture de fichiers YAML de configuration avec numéros de ligne (EF-MOD-06).

Une erreur de validation doit indiquer le fichier, la ligne et la correction attendue.
Pydantic donne l'emplacement logique de la valeur fautive (``modeles.1.prix.entree``) ;
ce module retrouve la ligne correspondante dans le fichier source.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from estran.interfaces.erreurs import ErreurConfiguration


@dataclass(frozen=True)
class SourceYaml:
    """Contenu d'un fichier YAML et son arbre de nœuds, pour retrouver les lignes."""

    fichier: Path
    donnees: dict[str, Any]
    noeud: yaml.Node | None

    def ligne(self, emplacement: Sequence[int | str]) -> int | None:
        """Ligne (à partir de 1) de la valeur désignée, ou de son parent le plus proche."""
        noeud = self.noeud
        ligne = noeud.start_mark.line + 1 if noeud is not None else None
        for partie in emplacement:
            suivant: yaml.Node | None = None
            if isinstance(noeud, yaml.MappingNode):
                for cle, valeur in noeud.value:
                    if cle.value == str(partie):
                        suivant = valeur
                        break
            elif (
                isinstance(noeud, yaml.SequenceNode)
                and isinstance(partie, int)
                and 0 <= partie < len(noeud.value)
            ):
                suivant = noeud.value[partie]
            if suivant is None:
                break
            noeud = suivant
            ligne = noeud.start_mark.line + 1
        return ligne

    def position(self, emplacement: Sequence[int | str]) -> str:
        ligne = self.ligne(emplacement)
        return f"{self.fichier}:{ligne}" if ligne is not None else str(self.fichier)


def lire_yaml(fichier: Path) -> SourceYaml:
    """Lit un fichier YAML dont la racine est un dictionnaire."""
    if not fichier.is_file():
        raise ErreurConfiguration(
            f"Fichier introuvable : {fichier}. Copiez l'exemple livré dans config/ "
            "ou indiquez le bon chemin."
        )
    texte = fichier.read_text(encoding="utf-8")
    try:
        noeud = yaml.compose(texte, Loader=yaml.SafeLoader)
        donnees = yaml.safe_load(texte)
    except yaml.YAMLError as exc:
        raise ErreurConfiguration(f"YAML illisible dans {fichier} : {exc}") from exc
    if donnees is None:
        donnees = {}
    if not isinstance(donnees, dict):
        raise ErreurConfiguration(f"{fichier} doit contenir un dictionnaire YAML à la racine.")
    return SourceYaml(fichier=fichier, donnees=donnees, noeud=noeud)


def valider[M: BaseModel](source: SourceYaml, modele: type[M]) -> M:
    """Valide le contenu avec ``modele`` ; une erreur cite fichier, ligne et correction."""
    try:
        return modele.model_validate(source.donnees)
    except ValidationError as exc:
        raise ErreurConfiguration(formater_erreurs(source, exc)) from exc


def _en_francais(erreur: Any) -> str:
    """Message d'erreur Pydantic en français, avec la correction attendue."""
    type_erreur = erreur["type"]
    ctx = erreur.get("ctx") or {}
    if type_erreur == "value_error":
        return str(ctx.get("error", erreur["msg"]))
    if type_erreur == "missing":
        return "valeur obligatoire absente : ajoutez-la"
    if type_erreur == "extra_forbidden":
        return "clé inconnue : vérifiez l'orthographe ou supprimez-la"
    if type_erreur in ("enum", "literal_error"):
        attendues = str(ctx.get("expected", "?")).replace(" or ", " ou ")
        return f"valeur non reconnue ; valeurs possibles : {attendues}"
    if type_erreur == "string_pattern_mismatch":
        return f"format incorrect ; attendu : {ctx.get('pattern', '?')}"
    if type_erreur in ("greater_than", "greater_than_equal", "less_than", "less_than_equal"):
        signes = {
            "greater_than": ">",
            "greater_than_equal": ">=",
            "less_than": "<",
            "less_than_equal": "<=",
        }
        borne = next(iter(ctx.values()), "?")
        return f"valeur hors limites ; attendu : {signes[type_erreur]} {borne}"
    if type_erreur in ("too_short", "too_long"):
        return "nombre d'éléments incorrect" + (
            f" ; au moins {ctx['min_length']}" if "min_length" in ctx else ""
        )
    if type_erreur.endswith("_parsing") or type_erreur.endswith("_type"):
        attendu = type_erreur.removesuffix("_parsing").removesuffix("_type")
        noms = {"int": "un entier", "float": "un nombre", "bool": "true ou false",
                "string": "du texte", "list": "une liste", "dict": "un dictionnaire",
                "model": "un dictionnaire", "frozen_set": "une liste"}  # fmt: skip
        return f"type incorrect ; attendu : {noms.get(attendu, attendu)}"
    return str(erreur["msg"])


def formater_erreurs(source: SourceYaml, erreur: ValidationError) -> str:
    lignes = [f"Configuration invalide dans {source.fichier} :"]
    for e in erreur.errors():
        emplacement = ".".join(str(p) for p in e["loc"]) or "(racine)"
        message = _en_francais(e)
        lignes.append(f"  - {source.position(e['loc'])} ({emplacement}) : {message}")
    return "\n".join(lignes)
