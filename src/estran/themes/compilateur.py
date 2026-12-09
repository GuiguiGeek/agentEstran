"""Compilation d'un thème et des réglages d'adaptation en propriétés CSS (ET-THM-02, ET-THM-04).

Trois couches, dans l'ordre (spécifications techniques, 11.2) :

1. thème de base, neutre et accessible ;
2. thème choisi, qui surcharge les jetons ; il est corrigé automatiquement s'il échoue au
   contrôle d'accessibilité (EF-THM-06) ;
3. réglages d'adaptation, toujours prioritaires.

Les préférences du système sont suivies par requêtes média : ``prefers-color-scheme``,
``prefers-contrast``, ``prefers-reduced-motion``, ``prefers-reduced-transparency`` et
``forced-colors`` (EF-THM-09). Un réglage explicite de l'utilisateur l'emporte sur le système.

Le CSS produit ne contient que des propriétés personnalisées ``--estran-*`` : les composants
de l'interface les consomment, sans aucune valeur de style en dur.
"""

from __future__ import annotations

from collections.abc import Mapping

from estran.themes.catalogue import DOSSIER_COUCHES, Catalogue, Theme, charger_couche
from estran.themes.jetons import Jeton, chaine_css_sure, fusionner, valeur_css
from estran.themes.modele import (
    ConfigInterface,
    Mode,
    PaletteGraphiques,
    Preference,
    ReglagesAdaptation,
)
from estran.themes.validateur import corriger

__all__ = ["compiler_css", "couche", "jetons_effectifs", "nom_variable"]

PREFIXE = "--estran-"
POLICES_ADAPTEES = {
    # Polices libres conçues pour la basse vision et pour la dyslexie (ET-THM-06), embarquées
    # dans estran.themes.polices et déclarées par l'API locale (@font-face). Luciole n'est
    # servie que si ses fichiers ont été ajoutés ; sinon Atkinson Hyperlegible prend le relais.
    "lisibilite": ["Luciole", "Atkinson Hyperlegible", "system-ui", "sans-serif"],
    "dyslexie": ["OpenDyslexic", "Lexend", "system-ui", "sans-serif"],
}
COULEURS_FORCEES = {
    "couleur.fond": "Canvas",
    "couleur.surface": "Canvas",
    "couleur.surface-relevee": "Canvas",
    "couleur.texte": "CanvasText",
    "couleur.texte-attenue": "CanvasText",
    "couleur.lien": "LinkText",
    "couleur.accent": "Highlight",
    "couleur.texte-sur-accent": "HighlightText",
    "couleur.bordure-controle": "CanvasText",
    "couleur.separateur": "GrayText",
    "couleur.focus": "Highlight",
    "couleur.selection-fond": "Highlight",
    "couleur.selection-texte": "HighlightText",
    "couleur.succes": "CanvasText",
    "couleur.alerte": "CanvasText",
    "couleur.erreur": "CanvasText",
    "couleur.info": "CanvasText",
    "graphique.fond": "Canvas",
    **{f"graphique.serie-{i}": "CanvasText" for i in range(1, 7)},
}


def nom_variable(chemin: str) -> str:
    return PREFIXE + chemin.replace(".", "-")


def couche(nom: str) -> dict[str, Jeton]:
    """Couche livrée, par nom de fichier : ``contraste-eleve-clair``, ``sombre-attenue``…"""
    return charger_couche(DOSSIER_COUCHES / f"{nom}.tokens.json")


def _mode_effectif(theme: Theme, reglages: ReglagesAdaptation) -> Mode:
    return Mode.SOMBRE if reglages.sombre_attenue else theme.manifeste.mode


def jetons_effectifs(
    theme: Theme, reglages: ReglagesAdaptation, *, contraste_eleve: bool | None = None
) -> dict[str, Jeton]:
    """Jetons du thème corrigé, avec les couches de couleur demandées par les réglages."""
    jetons, _ = corriger(theme.jetons, theme.manifeste.decorations)
    mode = _mode_effectif(theme, reglages)
    couches: list[Mapping[str, Jeton]] = [jetons]
    if reglages.sombre_attenue:
        couches.append(couche("sombre-attenue"))
    if contraste_eleve is None:
        contraste_eleve = reglages.contraste == "eleve"
    if contraste_eleve:
        couches.append(couche(f"contraste-eleve-{mode}"))
    if reglages.palette_graphiques is not PaletteGraphiques.THEME:
        couches.append(couche(f"palette-{reglages.palette_graphiques}-{mode}"))
    return fusionner(*couches)


def _declarations(variables: Mapping[str, str], indentation: str = "  ") -> str:
    return "\n".join(f"{indentation}{nom}: {valeur};" for nom, valeur in variables.items())


def _bloc(selecteur: str, variables: Mapping[str, str], media: str | None = None) -> str:
    if media is None:
        return f"{selecteur} {{\n{_declarations(variables)}\n}}"
    return f"@media {media} {{\n  {selecteur} {{\n{_declarations(variables, '    ')}\n  }}\n}}"


def _variables_theme(
    theme: Theme, jetons: Mapping[str, Jeton], reglages: ReglagesAdaptation
) -> dict[str, str]:
    mode = _mode_effectif(theme, reglages)
    # Les décorations baissent le contraste perçu : elles disparaissent en contraste élevé.
    decorer = reglages.decorations and reglages.contraste != "eleve"
    variables = {"color-scheme": "dark" if mode is Mode.SOMBRE else "light"}
    variables.update({nom_variable(c): valeur_css(j) for c, j in sorted(jetons.items())})
    for nom, valeur in sorted(theme.manifeste.decorations.items()):
        sure = chaine_css_sure(valeur, f"decorations.{nom}") if decorer else "none"
        variables[f"{PREFIXE}decor-{nom}"] = sure
    variables[f"{PREFIXE}decorations"] = "1" if decorer else "0"
    return variables


def _variables_adaptation(
    jetons: Mapping[str, Jeton], reglages: ReglagesAdaptation
) -> dict[str, str]:
    """Couche prioritaire : ce que l'utilisateur a réglé l'emporte toujours sur le thème."""
    r = reglages
    v: dict[str, str] = {}
    echelle = r.taille_texte / 100
    v[f"{PREFIXE}echelle-texte"] = f"{echelle:g}"
    for taille in ("typographie.taille-base", "typographie.taille-petite"):
        v[nom_variable(taille)] = f"calc({valeur_css(jetons[taille])} * {echelle:g})"
    if r.focus_epaisseur is not None:
        v[nom_variable("focus.epaisseur")] = f"{r.focus_epaisseur:g}px"
    if r.focus_decalage is not None:
        v[nom_variable("focus.decalage")] = f"{r.focus_decalage:g}px"
    v[f"{PREFIXE}curseur-echelle"] = "2" if r.curseur_agrandi else "1"
    if r.interlignage is not None:
        v[nom_variable("typographie.interlignage")] = f"{r.interlignage:g}"
    v[f"{PREFIXE}texte-espacement-lettres"] = (
        f"{r.espacement_lettres:g}em" if r.espacement_lettres is not None else "normal"
    )
    v[f"{PREFIXE}texte-espacement-mots"] = (
        f"{r.espacement_mots:g}em" if r.espacement_mots is not None else "normal"
    )
    v[f"{PREFIXE}texte-espacement-paragraphes"] = (
        f"{r.espacement_paragraphes:g}em" if r.espacement_paragraphes is not None else "1em"
    )
    if r.police != "theme":
        pile = valeur_css(Jeton("police", "fontFamily", POLICES_ADAPTEES[r.police]))
        v[nom_variable("typographie.police-texte")] = pile
        v[nom_variable("typographie.police-titre")] = pile
    if r.animations is Preference.REDUITES:
        v.update(_SANS_ANIMATION)
    if r.transparences is Preference.REDUITES:
        v.update(_SANS_TRANSPARENCE)
    v[f"{PREFIXE}sons"] = "1" if r.sons else "0"
    return v


_SANS_ANIMATION = {
    nom_variable("animation.duree-courte"): "0.01ms",
    nom_variable("animation.duree-longue"): "0.01ms",
    f"{PREFIXE}animations": "0",
}
_SANS_TRANSPARENCE = {
    nom_variable("transparence.voile"): "1",
    nom_variable("transparence.flou"): "0",
}


def _couleurs_seules(jetons: Mapping[str, Jeton]) -> dict[str, str]:
    return {
        nom_variable(c): valeur_css(j)
        for c, j in sorted(jetons.items())
        if c.startswith("couleur.")
    }


def _blocs_theme(
    theme: Theme, reglages: ReglagesAdaptation, selecteur: str, media: str | None
) -> list[str]:
    jetons = jetons_effectifs(theme, reglages)
    variables = _variables_theme(theme, jetons, reglages) | _variables_adaptation(jetons, reglages)
    blocs = [_bloc(selecteur, variables, media)]
    if reglages.contraste == "systeme":
        eleve = jetons_effectifs(theme, reglages, contraste_eleve=True)
        condition = "(prefers-contrast: more)" + (f" and {media}" if media else "")
        sans_decor = {f"{PREFIXE}decor-{nom}": "none" for nom in theme.manifeste.decorations}
        sans_decor[f"{PREFIXE}decorations"] = "0"
        blocs.append(_bloc(selecteur, _couleurs_seules(eleve) | sans_decor, condition))
    return blocs


def compiler_css(
    catalogue: Catalogue, config: ConfigInterface | None = None, selecteur: str = ":root"
) -> str:
    """Feuille de style des propriétés ``--estran-*`` pour la configuration donnée."""
    config = config or ConfigInterface()
    r = config.reglages
    blocs: list[str] = []
    utilises: list[Theme] = []
    if config.theme == "systeme":
        clair, sombre = catalogue.theme("estran-clair"), catalogue.theme("estran-sombre")
        if r.schema_couleurs == "clair":
            utilises = [clair]
        elif r.schema_couleurs == "sombre":
            utilises = [sombre]
        else:
            utilises = [clair, sombre]
    else:
        utilises = [catalogue.theme(config.theme)]
    for theme, media in zip(utilises, (None, "(prefers-color-scheme: dark)"), strict=False):
        blocs += _blocs_theme(theme, r, selecteur, media)
    if r.animations is Preference.SYSTEME:
        blocs.append(_bloc(selecteur, _SANS_ANIMATION, "(prefers-reduced-motion: reduce)"))
    if r.transparences is Preference.SYSTEME:
        blocs.append(_bloc(selecteur, _SANS_TRANSPARENCE, "(prefers-reduced-transparency: reduce)"))
    forcees = {nom_variable(c): v for c, v in COULEURS_FORCEES.items()}
    forcees[nom_variable("ombre.relief")] = "none"
    forcees[f"{PREFIXE}decorations"] = "0"
    for theme in utilises:
        forcees.update({f"{PREFIXE}decor-{nom}": "none" for nom in theme.manifeste.decorations})
    forcees.update(_SANS_TRANSPARENCE)
    blocs.append(_bloc(selecteur, forcees, "(forced-colors: active)"))
    entete = "/* Généré par Estran à partir des jetons de thème : ne pas modifier à la main. */"
    return entete + "\n" + "\n\n".join(blocs) + "\n"
