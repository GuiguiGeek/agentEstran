"""Réécriture d'un fichier YAML de configuration en gardant ses commentaires (ADR 0049).

Les fichiers livrés dans ``config/`` sont aussi leur propre documentation : les commentaires
expliquent chaque clé. Un formulaire qui les réécrirait avec ``yaml.safe_dump`` les
effacerait. Sans dépendance de plus, ce module :

1. relève, dans le texte d'origine, les lignes de commentaire et les lignes vides qui
   précèdent chaque clé (rattachées à la première clé qui suit, à n'importe quelle
   profondeur) et le commentaire de fin de ligne de chaque valeur simple ;
2. écrit les nouvelles données en bloc, clé après clé, en remettant ces commentaires devant
   les mêmes clés.

Une clé nouvelle n'a pas de commentaire ; une clé retirée emporte les siens. Le résultat est
relu et comparé aux données : au moindre écart, l'écriture retombe sur ``yaml.safe_dump``
(données exactes, commentaires d'en-tête seuls).
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import yaml

__all__ = ["Commentaires", "ecrire_yaml_commente", "relever_commentaires"]

Chemin = tuple[str | int, ...]


@dataclass
class Commentaires:
    #: Lignes (commentaires ou vides) placées avant la clé désignée.
    avant: dict[Chemin, list[str]] = field(default_factory=dict)
    #: Commentaire en fin de ligne d'une clé, sans le « # ».
    fin_de_ligne: dict[Chemin, str] = field(default_factory=dict)
    #: Colonne du « # » de ce commentaire, pour garder l'alignement.
    colonne: dict[Chemin, int] = field(default_factory=dict)
    #: Texte source d'une valeur écrite sur une ligne, et sa valeur : réutilisé tel quel
    #: (guillemets, style « { a: 1 } ») si la valeur n'a pas changé.
    source: dict[Chemin, tuple[str, Any]] = field(default_factory=dict)
    #: Lignes après la dernière clé.
    pied: list[str] = field(default_factory=list)

    def aide(self, chemin: Chemin) -> str:
        """Texte d'aide d'une clé : ses commentaires, sans les lignes de code commentées."""
        lignes = [
            ligne.strip().removeprefix("#").strip()
            for ligne in self.avant.get(chemin, [])
            if ligne.strip().startswith("#") and not ligne.strip().startswith("# yaml-language")
        ]
        # Un bloc séparé par une ligne vide peut concerner la clé précédente : ne garder que
        # le dernier paragraphe, collé à la clé.
        bloc = self.avant.get(chemin, [])
        dernier: list[str] = []
        for ligne in reversed(bloc):
            propre = ligne.strip()
            if not propre:
                break
            if propre.startswith("# yaml-language"):
                continue
            dernier.insert(0, propre.removeprefix("#").strip())
        lignes = dernier or lignes
        if chemin in self.fin_de_ligne:
            lignes.append(self.fin_de_ligne[chemin])
        return " ".join(x for x in lignes if x and not _ressemble_a_du_yaml(x))


def _ressemble_a_du_yaml(texte: str) -> bool:
    """« veilleur: » ou « - nom: x » : exemple commenté, pas une explication."""
    debut = texte.split(" ", 1)[0]
    return debut.endswith(":") or texte.startswith("- ")


def _cles(
    noeud: yaml.Node,
    chemin: Chemin,
    lignes: dict[int, Chemin],
    fins: dict[Chemin, Any],
    texte_bloc: set[int],
) -> None:
    if isinstance(noeud, yaml.ScalarNode) and noeud.style in ("|", ">"):
        texte_bloc.update(range(noeud.start_mark.line + 1, noeud.end_mark.line + 1))
    if isinstance(noeud, yaml.MappingNode):
        for cle, valeur in noeud.value:
            sous = (*chemin, str(cle.value))
            lignes.setdefault(cle.start_mark.line, sous)
            fins[sous] = (cle, valeur)
            _cles(valeur, sous, lignes, fins, texte_bloc)
    elif isinstance(noeud, yaml.SequenceNode):
        for i, element in enumerate(noeud.value):
            sous = (*chemin, i)
            if isinstance(element, yaml.MappingNode) and element.value:
                lignes.setdefault(element.value[0][0].start_mark.line, (*sous, "\0"))
            elif isinstance(element, yaml.ScalarNode):
                fins[sous] = (None, element)
            _cles(element, sous, lignes, fins, texte_bloc)


def _sur_une_ligne(noeud: yaml.Node) -> bool:
    if isinstance(noeud, yaml.ScalarNode):
        return noeud.style not in ("|", ">") and noeud.start_mark.line == noeud.end_mark.line
    return bool(getattr(noeud, "flow_style", False)) and (
        noeud.start_mark.line == noeud.end_mark.line
    )


def relever_commentaires(texte: str) -> Commentaires:
    """Commentaires du texte YAML, rattachés aux clés qu'ils précèdent."""
    resultat = Commentaires()
    try:
        noeud = yaml.compose(texte, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return resultat
    lignes_cles: dict[int, Chemin] = {}
    fins: dict[Chemin, Any] = {}
    texte_bloc: set[int] = set()
    if noeud is not None:
        _cles(noeud, (), lignes_cles, fins, texte_bloc)
    lignes = texte.splitlines()
    tampon: list[str] = []
    for numero, ligne in enumerate(lignes):
        if numero in lignes_cles:
            chemin = lignes_cles[numero]
            if chemin and chemin[-1] == "\0":  # premier élément d'un dictionnaire de liste
                resultat.avant[chemin[:-1]] = tampon
            else:
                resultat.avant[chemin] = tampon
            tampon = []
        elif numero not in texte_bloc and (not ligne.strip() or ligne.lstrip().startswith("#")):
            tampon.append(ligne)
    resultat.pied = tampon
    for chemin, (cle, valeur) in fins.items():
        if _sur_une_ligne(valeur):
            ligne = lignes[valeur.start_mark.line]
            brut = ligne[valeur.start_mark.column : valeur.end_mark.column]
            with contextlib.suppress(yaml.YAMLError):
                resultat.source[chemin] = (brut, yaml.safe_load(brut))
            marque = valeur.end_mark
        elif cle is not None and isinstance(valeur, yaml.MappingNode | yaml.SequenceNode):
            marque = cle.end_mark  # commentaire sur la ligne « cle: » d'un bloc
        else:
            continue
        if marque.line >= len(lignes):
            continue
        ligne = lignes[marque.line]
        reste = ligne[marque.column :]
        if cle is not None and marque is cle.end_mark:
            reste = reste.lstrip().removeprefix(":")
        if "#" in reste and not reste.split("#", 1)[0].strip():
            resultat.fin_de_ligne[chemin] = reste.split("#", 1)[1].strip()
            resultat.colonne[chemin] = ligne.rindex("#" + reste.split("#", 1)[1])
    return resultat


def _simple(valeur: Any) -> str:
    texte = yaml.safe_dump(
        valeur, default_flow_style=True, allow_unicode=True, width=1_000_000, sort_keys=False
    )
    return texte.removesuffix("\n").removesuffix("...").strip()


def _valeur(valeur: Any, chemin: Chemin, c: Commentaires) -> str:
    brut = c.source.get(chemin)
    if brut is not None and brut[1] == valeur and type(brut[1]) is type(valeur):
        return brut[0]
    return _simple(valeur)


def _ligne(retrait: str, debut: str, valeur: str, chemin: Chemin, c: Commentaires) -> str:
    ligne = f"{retrait}{debut}{valeur}".rstrip()
    if chemin in c.fin_de_ligne:
        colonne = max(c.colonne.get(chemin, 0), len(ligne) + 1)
        ligne = f"{ligne.ljust(colonne)}# {c.fin_de_ligne[chemin]}"
    return ligne


def _bloc(valeur: Any) -> bool:
    return (isinstance(valeur, Mapping) and bool(valeur)) or (
        isinstance(valeur, list) and any(isinstance(x, Mapping | list) for x in valeur)
    )


def _texte_multiligne(retrait: str, debut: str, valeur: str) -> list[str]:
    indication = "|" if valeur.endswith("\n") else "|-"
    lignes = [f"{retrait}{debut}{indication}"]
    lignes += [f"{retrait}  {x}" if x else "" for x in valeur.removesuffix("\n").split("\n")]
    return lignes


def _emettre(valeur: Any, chemin: Chemin, retrait: str, c: Commentaires) -> list[str]:
    sortie: list[str] = []
    if isinstance(valeur, Mapping):
        for cle, v in valeur.items():
            sous = (*chemin, str(cle))
            sortie += c.avant.get(sous, [])
            debut = f"{_simple(cle)}: "
            if sous in c.source and c.source[sous][1] == v and _bloc(v):
                sortie.append(_ligne(retrait, debut, c.source[sous][0], sous, c))
            elif _bloc(v):
                sortie.append(_ligne(retrait, debut.rstrip(), "", sous, c))
                sortie += _emettre(v, sous, retrait + "  ", c)
            elif isinstance(v, str) and "\n" in v and v.strip():
                sortie += _texte_multiligne(retrait, debut, v)
            else:
                sortie.append(_ligne(retrait, debut, _valeur(v, sous, c), sous, c))
    else:
        for i, element in enumerate(valeur):
            sous = (*chemin, i)
            sortie += c.avant.get(sous, [])
            if isinstance(element, Mapping) and element:
                lignes = _emettre(element, sous, retrait + "  ", c)
                # Le premier élément du dictionnaire porte le tiret.
                for j, ligne in enumerate(lignes):
                    if ligne.startswith(retrait + "  ") and not ligne.lstrip().startswith("#"):
                        lignes[j] = f"{retrait}- {ligne[len(retrait) + 2 :]}"
                        break
                sortie += lignes
            elif _bloc(element):
                sortie.append(f"{retrait}-")
                sortie += _emettre(element, sous, retrait + "  ", c)
            else:
                sortie.append(_ligne(retrait, "- ", _valeur(element, sous, c), sous, c))
    return sortie


def ecrire_yaml_commente(donnees: Mapping[str, Any], texte_origine: str = "") -> str:
    """Texte YAML de ``donnees``, avec les commentaires de ``texte_origine`` à leur place."""
    c = relever_commentaires(texte_origine)
    lignes = _emettre(donnees, (), "", c) + c.pied
    texte = "\n".join(lignes).rstrip("\n") + "\n"
    try:
        relu = yaml.safe_load(texte)
    except yaml.YAMLError:
        relu = None
    if (relu or {}) == dict(donnees):
        return texte
    entete = [x for x in texte_origine.splitlines() if x.startswith("#")]
    entete = entete[
        : next((i for i, x in enumerate(texte_origine.splitlines()) if not x.startswith("#")), 0)
    ]
    corps = yaml.safe_dump(dict(donnees), allow_unicode=True, sort_keys=False, width=100)
    return "\n".join([*entete, corps]).lstrip("\n")
