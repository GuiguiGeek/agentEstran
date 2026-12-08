"""Normalisation du texte pour la recherche floue et les hashtags (EF-RAG-06, EF-RAG-07)."""

from __future__ import annotations

import re
import unicodedata

_MOT = re.compile(r"[\w][\w\-.']*[\w]|[\w]", re.UNICODE)

#: Mots vides français et anglais : ni termes de recherche, ni hashtags.
MOTS_VIDES = frozenset(
    """
    a à afin ai aie aient ainsi alors as au aucun aupres auquel aussi autre autres aux avait
    avant avec avoir c ça car ce ceci cela celle celles celui ces cet cette ceux chaque chez
    comme comment d dans de des deja depuis dès donc dont du elle elles en encore entre est et
    etaient etait ete etre eu eux fait faire fois font hors il ils j je jusqu l la le les leur
    leurs lors lorsque lui m ma mais me meme mes moi moins mon n ne ni non nos notre nous on ont
    ou où par parce pas peu peut plus pour pourquoi qu quand que quel quelle quelles quels qui
    quoi s sa sans se selon ses si son sont sous sur ta te tes toi ton tous tout toute toutes
    tres trop tu un une vers vos votre vous y
    about above after again all also am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had
    has have having he her here hers him his how i if in into is it its itself just me more most
    my no nor not now of off on once only or other our ours out over own same she should so some
    such than that the their theirs them then there these they this those through to too under
    until up very was we were what when where which while who whom why will with would you your
    """.split()  # noqa: SIM905
)


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def normaliser_texte(texte: str) -> str:
    """Minuscules et sans accents : « Éléonore » et « eleonore » se retrouvent."""
    return sans_accents(texte).casefold()


def mots(texte: str) -> list[str]:
    """Mots du texte normalisé (lettres, chiffres, ``_``, ``-``, ``.`` et ``'`` internes)."""
    return _MOT.findall(normaliser_texte(texte))


def termes(texte: str, longueur_min: int = 3) -> list[str]:
    """Mots porteurs de sens : assez longs, hors mots vides, élisions retirées (« l'agent »)."""
    resultat = []
    for mot in mots(texte):
        mot = re.sub(r"^[a-z]'", "", mot)
        if len(mot) >= longueur_min and mot not in MOTS_VIDES and not mot.isdigit():
            resultat.append(mot)
    return resultat


def singulier(mot: str) -> str:
    """Singulier approché pour le français et l'anglais, sans dictionnaire.

    Assez fiable pour regrouper des hashtags (« agents » → « agent », « jeux » → « jeu ») ;
    les exceptions se règlent dans la table de synonymes du projet.
    """
    if len(mot) <= 3:
        return mot
    if mot.endswith(("eaux", "eux")):
        return mot[:-1]
    if mot.endswith("aux") and len(mot) > 4:
        return mot[:-3] + "al"
    if mot.endswith("ies") and len(mot) > 4:
        return mot[:-3] + "y"
    if mot.endswith("ous") or (
        mot.endswith("s") and not mot.endswith(("ss", "us", "is", "os", "as"))
    ):
        return mot[:-1]
    return mot
