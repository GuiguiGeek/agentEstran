"""Modifier des valeurs d'un fichier YAML de configuration sans en perdre les commentaires.

PyYAML ne garde pas les commentaires quand on relit puis réécrit un fichier, et les fichiers
de ``config/`` sont commentés pour être lus par un humain. L'assistant de premier lancement
(ADR 0043) remplace donc la seule portion de texte qui porte la valeur : le nœud est
retrouvé par ``yaml.compose`` (positions exactes dans le texte), sa valeur est réécrite en
style compact (``[a, b]``, ``"texte"``), et le reste du fichier ne bouge pas.

Un chemin est une suite de clés ; dans une liste, ``"nom=local-leger"`` désigne l'élément
dont le champ ``nom`` vaut ``local-leger``. Une clé absente d'un dictionnaire en blocs est
ajoutée à la fin de ce dictionnaire, avec son indentation. Le résultat est relu : la valeur
doit s'y retrouver, sinon rien n'est écrit.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, cast

import yaml

from estran.interfaces.erreurs import ErreurConfiguration

__all__ = ["ajouter_element", "ecrire_valeurs", "modifier_yaml", "valeur_compacte"]

Chemin = Sequence[str]


def valeur_compacte(valeur: Any) -> str:
    """Valeur YAML sur une ligne : ``fr``, ``true``, ``[1, 2]``, ``{a: 1}``, ``null``."""
    texte = yaml.safe_dump(
        valeur, default_flow_style=True, allow_unicode=True, width=10_000, sort_keys=False
    ).strip()
    if texte.endswith("\n..."):
        texte = texte[: -len("\n...")]
    elif texte.endswith("..."):
        texte = texte[:-3].rstrip()
    return texte


def _cle(noeud: yaml.Node) -> str:
    return str(noeud.value) if isinstance(noeud, yaml.ScalarNode) else ""


def _cle_de(noeud: yaml.Node, partie: str) -> yaml.Node | None:
    if isinstance(noeud, yaml.MappingNode):
        for cle, _valeur in noeud.value:
            if _cle(cle) == partie:
                return cast(yaml.Node, cle)
    return None


def _enfant(noeud: yaml.Node, partie: str) -> yaml.Node | None:
    if isinstance(noeud, yaml.MappingNode):
        for cle, valeur in noeud.value:
            if _cle(cle) == partie:
                return cast(yaml.Node, valeur)
        return None
    if isinstance(noeud, yaml.SequenceNode):
        champ, egal, attendu = partie.partition("=")
        if not egal:
            return None
        for element in noeud.value:
            if isinstance(element, yaml.MappingNode):
                trouve = _enfant(element, champ)
                if isinstance(trouve, yaml.ScalarNode) and trouve.value == attendu:
                    return cast(yaml.Node, element)
        return None
    return None


def _en_ligne(noeud: yaml.Node) -> bool:
    return bool(getattr(noeud, "flow_style", False))


def _fin_de_ligne(texte: str, index: int) -> int:
    fin = texte.find("\n", index)
    return len(texte) if fin < 0 else fin


def _bloc(cle: str, reste: Sequence[str], valeur: Any, indentation: int) -> str:
    """Lignes à insérer pour ``cle`` (et les clés manquantes en dessous)."""
    for partie in reversed(reste):
        valeur = {partie: valeur}
    marge = " " * indentation
    if isinstance(valeur, dict) and valeur:
        corps = yaml.safe_dump(
            {cle: valeur}, default_flow_style=False, allow_unicode=True, sort_keys=False
        )
        return "".join(marge + ligne + "\n" for ligne in corps.splitlines())
    return f"{marge}{cle}: {valeur_compacte(valeur)}\n"


def _remplacer(texte: str, chemin: Chemin, valeur: Any) -> str:
    racine = yaml.compose(texte) if texte.strip() else None
    if racine is None:
        return (
            texte
            + ("" if not texte or texte.endswith("\n") else "\n")
            + _bloc(chemin[0], chemin[1:], valeur, 0)
        )
    noeud: yaml.Node = racine
    cle: yaml.Node | None = None
    for i, partie in enumerate(chemin):
        enfant = _enfant(noeud, partie)
        if enfant is not None:
            cle = _cle_de(noeud, partie)
            noeud = enfant
            continue
        if not isinstance(noeud, yaml.MappingNode) or _en_ligne(noeud) or "=" in partie:
            raise ErreurConfiguration(
                f"Impossible d'ajouter {'.'.join(chemin)} : la valeur parente n'est pas un "
                "dictionnaire en blocs."
            )
        if noeud.value:
            premiere_cle = noeud.value[0][0]
            indentation = premiere_cle.start_mark.column
            derniere = noeud.value[-1][1]
            # Fin de la dernière valeur, ramenée en fin de ligne (sans manger un commentaire).
            fin = derniere.end_mark.index
            fin_propre = fin > 0 and texte[fin - 1] == "\n"
            position = fin if fin_propre else _fin_de_ligne(texte, fin) + 1
            if position > len(texte):
                texte += "\n"
                position = len(texte)
        else:
            indentation = noeud.start_mark.column
            position = len(texte)
        insertion = _bloc(partie, chemin[i + 1 :], valeur, indentation)
        return texte[:position] + insertion + texte[position:]

    if isinstance(noeud, yaml.ScalarNode) or _en_ligne(noeud):
        debut, fin = noeud.start_mark.index, noeud.end_mark.index
        return texte[:debut] + valeur_compacte(valeur) + texte[fin:]
    # Valeur en blocs (liste ou dictionnaire sur plusieurs lignes) : remplacée en entier par
    # sa forme compacte, sur la ligne de la clé (un commentaire de cette ligne est gardé).
    if cle is None:
        raise ErreurConfiguration("Impossible de remplacer la racine du fichier.")
    deux_points = texte.find(":", cle.end_mark.index) + 1
    fin_ligne = _fin_de_ligne(texte, deux_points)
    commentaire = texte[deux_points:fin_ligne].strip()
    fin = noeud.end_mark.index
    if fin > 0 and texte[fin - 1] == "\n":
        fin -= 1
    suite = f"  {commentaire}" if commentaire else ""
    return texte[:deux_points] + " " + valeur_compacte(valeur) + suite + texte[fin:]


def _lire(donnees: Any, chemin: Chemin) -> Any:
    for partie in chemin:
        if isinstance(donnees, dict):
            donnees = donnees.get(partie)
        elif isinstance(donnees, list):
            champ, _, attendu = partie.partition("=")
            donnees = next(
                (e for e in donnees if isinstance(e, dict) and str(e.get(champ)) == attendu),
                None,
            )
        else:
            return None
    return donnees


def modifier_yaml(texte: str, changements: Iterable[tuple[Chemin, Any]]) -> str:
    """Applique les changements au texte YAML ; lève ``ErreurConfiguration`` sinon."""
    for chemin, valeur in changements:
        if not chemin:
            raise ErreurConfiguration("Chemin YAML vide.")
        try:
            texte = _remplacer(texte, chemin, valeur)
            relu = yaml.safe_load(texte)
        except yaml.YAMLError as exc:
            raise ErreurConfiguration(f"YAML invalide après modification : {exc}") from exc
        if _lire(relu, chemin) != valeur:
            raise ErreurConfiguration(
                f"La modification de {'.'.join(chemin)} n'a pas donné la valeur attendue."
            )
    return texte


def ecrire_valeurs(fichier: Path, changements: Iterable[tuple[Chemin, Any]]) -> None:
    """Modifie ``fichier`` (créé s'il manque) par remplacement atomique."""
    try:
        texte = fichier.read_text(encoding="utf-8")
    except FileNotFoundError:
        texte = ""
    nouveau = modifier_yaml(texte, list(changements))
    if nouveau == texte:
        return
    fichier.parent.mkdir(parents=True, exist_ok=True)
    provisoire = fichier.with_name(fichier.name + ".tmp")
    provisoire.write_text(nouveau, encoding="utf-8", newline="\n")
    provisoire.replace(fichier)


def _inserer_element(texte: str, liste: Chemin, element: dict[str, Any]) -> str:
    racine = yaml.compose(texte) if texte.strip() else None
    noeud: yaml.Node | None = racine
    for partie in liste:
        noeud = _enfant(noeud, partie) if noeud is not None else None
    if not isinstance(noeud, yaml.SequenceNode) or _en_ligne(noeud) or not noeud.value:
        raise ErreurConfiguration(
            f"Impossible d'ajouter à {'.'.join(liste)} : ce n'est pas une liste en blocs non vide."
        )
    premier = noeud.value[0]
    # « - nom: x » : le tiret est deux colonnes avant le contenu de l'élément.
    marge = " " * max(0, premier.start_mark.column - 2)
    corps = yaml.safe_dump(
        [element], default_flow_style=None, allow_unicode=True, sort_keys=False, width=10_000
    )
    bloc = "".join(marge + ligne + "\n" for ligne in corps.splitlines())
    fin = noeud.value[-1].end_mark.index
    position = fin if fin > 0 and texte[fin - 1] == "\n" else _fin_de_ligne(texte, fin) + 1
    if position > len(texte):
        texte += "\n"
        position = len(texte)
    return texte[:position] + "\n" + bloc + texte[position:]


def ajouter_element(
    fichier: Path, liste: Chemin, element: dict[str, Any], *, cle: str = "nom"
) -> bool:
    """Ajoute ``element`` à la liste ``liste`` de ``fichier`` ; rend ``False`` s'il y était.

    Un élément de même ``cle`` existant est mis à jour champ par champ (commentaires gardés).
    """
    texte = fichier.read_text(encoding="utf-8")
    existants = _lire(yaml.safe_load(texte), liste) or []
    selecteur = f"{cle}={element[cle]}"
    if any(isinstance(e, dict) and str(e.get(cle)) == str(element[cle]) for e in existants):
        champs = [(champ, v) for champ, v in element.items() if champ != cle]
        ecrire_valeurs(fichier, [((*liste, selecteur, champ), v) for champ, v in champs])
        return False
    try:
        nouveau = _inserer_element(texte, liste, element)
        relu = yaml.safe_load(nouveau)
    except yaml.YAMLError as exc:
        raise ErreurConfiguration(f"YAML invalide après ajout : {exc}") from exc
    if _lire(relu, (*liste, selecteur)) != element:
        raise ErreurConfiguration(f"L'ajout à {'.'.join(liste)} n'a pas donné l'élément attendu.")
    provisoire = fichier.with_name(fichier.name + ".tmp")
    provisoire.write_text(nouveau, encoding="utf-8", newline="\n")
    provisoire.replace(fichier)
    return True
