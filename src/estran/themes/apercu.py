"""Galerie d'aperçu des thèmes : page HTML autonome, accessible, pour relire les thèmes livrés.

Chaque thème est rendu dans sa propre zone, avec les mêmes propriétés ``--estran-*`` que
l'interface réelle : titres, texte, lien, boutons, champ, états, graphique avec motifs et
tableau de données, contrastes mesurés et revue d'originalité.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

from estran.themes import contrat
from estran.themes.catalogue import Catalogue, Theme
from estran.themes.compilateur import compiler_css, couche
from estran.themes.couleurs import Vision, simuler
from estran.themes.jetons import couleur
from estran.themes.modele import ConfigInterface, PaletteGraphiques
from estran.themes.validateur import corriger

__all__ = ["generer_apercu"]

# Motifs des séries : l'information ne repose jamais sur la couleur seule (EF-ACC-05).
MOTIFS = (
    "none",
    "repeating-linear-gradient(45deg, rgb(0 0 0 / 0.35) 0 3px, transparent 3px 8px)",
    "radial-gradient(circle, rgb(0 0 0 / 0.4) 1.5px, transparent 2px) 0 0 / 7px 7px",
    "repeating-linear-gradient(0deg, rgb(0 0 0 / 0.35) 0 2px, transparent 2px 7px)",
    "repeating-linear-gradient(90deg, rgb(0 0 0 / 0.35) 0 2px, transparent 2px 7px)",
    "repeating-linear-gradient(-45deg, rgb(255 255 255 / 0.45) 0 3px, transparent 3px 8px)",
)
DONNEES = (
    ("Planifier", 72),
    ("Coder", 54),
    ("Relire", 38),
    ("Tester", 61),
    ("Résumer", 27),
    ("Archiver", 45),
)

STYLE_COMMUN = (Path(__file__).parent / "apercu.css").read_text(encoding="utf-8")


def _graphique(theme: Theme) -> str:
    maximum = max(v for _, v in DONNEES)
    barres = "".join(
        f'<div class="barre"><span>{escape(nom)}</span>'
        f'<span class="trait" style="width:{100 * v / maximum:.0f}%;'
        f' background: {MOTIFS[i]}, var(--estran-graphique-serie-{i + 1});"></span>'
        f"<span>{v}</span></div>"
        for i, (nom, v) in enumerate(DONNEES)
    )
    lignes = "".join(f'<tr><th scope="row">{escape(n)}</th><td>{v}</td></tr>' for n, v in DONNEES)
    return (
        f'<figure class="graphique carte" aria-labelledby="leg-{theme.id}">'
        f'<figcaption id="leg-{theme.id}"><strong>Cartes traitées par type de tâche</strong> '
        f'<span class="petit attenue">(« Planifier » en tête avec 72, « Résumer » dernier avec 27)'
        f"</span></figcaption>"
        f'<div class="barres" aria-hidden="true">{barres}</div>'
        "<details><summary>Tableau des données</summary><table>"
        '<caption class="visuellement-cache">Cartes traitées par type de tâche</caption>'
        '<thead><tr><th scope="col">Tâche</th><th scope="col">Cartes</th></tr></thead>'
        f"<tbody>{lignes}</tbody></table></details></figure>"
    )


def _contrastes(theme: Theme) -> str:
    _, rapport = corriger(theme.jetons, theme.manifeste.decorations)
    cles = [
        ("couleur.texte", "couleur.fond"),
        ("couleur.texte-attenue", "couleur.surface"),
        ("couleur.lien", "couleur.fond"),
        ("couleur.texte-sur-accent", "couleur.accent"),
        ("couleur.bordure-controle", "couleur.surface"),
        ("couleur.focus", "couleur.fond"),
    ]
    minimum = {(p.avant_plan, p.fond): p.minimum for p in contrat.PAIRES}
    lignes = "".join(
        f"<tr><td><code>{a.split('.')[1]}</code> sur <code>{f.split('.')[1]}</code></td>"
        f"<td>{rapport.contrastes[(a, f)]:.1f}:1</td><td>{minimum[(a, f)]:g}:1</td></tr>"
        for a, f in cles
    )
    etat = (
        "conforme"
        if rapport.conforme
        else f"{len(rapport.erreurs)} point(s) corrigé(s) automatiquement"
    )
    return (
        f"<details><summary>Contrastes mesurés : {etat}</summary><table><thead><tr>"
        f'<th scope="col">Paire</th><th scope="col">Mesuré</th><th scope="col">Minimum</th>'
        f"</tr></thead><tbody>{lignes}</tbody></table></details>"
    )


def _revue(theme: Theme) -> str:
    revue = theme.manifeste.revue_originalite
    if revue is None:
        return ""
    points = "".join(f"<li>{escape(e)}</li>" for e in revue.elements_verifies)
    return (
        f'<details><summary>Revue d\'originalité</summary><p class="petit">Inspiration : '
        f'{escape(revue.inspiration)}.</p><ul class="petit">{points}</ul>'
        f'<p class="petit">{escape(revue.conclusion)}</p></details>'
    )


def _section(theme: Theme) -> str:
    m = theme.manifeste
    t = theme.id
    genre = "Inspiration pop culture" if m.pop_culture else "Thème de base"
    return f"""
<section class="apercu apercu-{t}" aria-labelledby="titre-{t}" lang="fr">
  <h2 id="titre-{t}">{escape(m.nom)}</h2>
  <p class="attenue">{genre} · mode {m.mode} · <code>{t}</code></p>
  <p>{escape(m.description)}</p>
  <div class="carte">
    <h3>Carte en cours</h3>
    <p class="attenue">Texte secondaire : l'agent relit la bible du projet avant d'agir.</p>
    <p><a href="#titre-{t}">Lien vers la carte</a> ·
      <span class="petit">petit texte à 14 px</span></p>
    <div class="actions">
      <button class="bouton" type="button">Approuver</button>
      <button class="bouton secondaire" type="button">Reporter</button>
    </div>
    <div class="champ"><label for="champ-{t}">Consigne pour l'agent</label>
      <input id="champ-{t}" type="text" value="Résumer les décisions" aria-describedby="aide-{t}">
      <span id="aide-{t}" class="petit attenue">200 caractères au plus.</span></div>
    <ul class="etats" aria-label="États">
      <li class="etat succes"><span aria-hidden="true">✔ </span>Réussi</li>
      <li class="etat alerte"><span aria-hidden="true">▲ </span>Budget à 80 %</li>
      <li class="etat erreur"><span aria-hidden="true">✖ </span>Échec</li>
      <li class="etat info"><span aria-hidden="true">ℹ </span>Information</li>
    </ul>
  </div>
  <div class="carte relevee"><p>Surface relevée, pour les panneaux et dialogues.</p></div>
  {_graphique(theme)}
  {_contrastes(theme)}
  {_revue(theme)}
</section>"""


def _palettes_daltonisme() -> str:
    blocs = []
    for palette in PaletteGraphiques:
        if palette is PaletteGraphiques.THEME:
            continue
        for mode in ("clair", "sombre"):
            jetons = couche(f"palette-{palette}-{mode}")
            series = [couleur(jetons[s]) for s in contrat.SERIES]
            fond = couleur(jetons["graphique.fond"])
            lignes = []
            for vision in (Vision.NORMALE, Vision(palette.value)):
                cases = "".join(
                    f'<span class="case" style="background:{simuler(c, vision).hex}"></span>'
                    for c in series
                )
                lignes.append(
                    f'<div class="nuancier"><span>Vision {vision.value}</span>{cases}</div>'
                )
            blocs.append(
                f'<div style="background:{fond.hex};color:{"#000" if mode == "clair" else "#fff"};'
                f'padding:.75rem;border-radius:8px;margin:.5rem 0">'
                f"<strong>{palette.value}, fond {mode}</strong>{''.join(lignes)}</div>"
            )
    return (
        '<section class="entete" aria-labelledby="titre-daltonisme"><h2 id="titre-daltonisme">'
        "Palettes des graphiques adaptées aux daltonismes</h2><p>Chaque palette est montrée telle "
        "qu'elle est perçue en vision normale et avec le daltonisme visé (simulation de Machado "
        "et al., 2009). Les cases sont décoratives : les graphiques réels portent aussi un motif "
        "et un libellé par série.</p>" + "".join(blocs) + "</section>"
    )


def generer_apercu(catalogue: Catalogue) -> str:
    # Thèmes de base d'abord, puis les thèmes d'inspiration pop culture.
    themes = sorted(catalogue.themes(), key=lambda t: (t.manifeste.pop_culture, t.manifeste.nom))
    feuilles = "\n".join(
        compiler_css(catalogue, ConfigInterface(theme=t.id), selecteur=f".apercu-{t.id}")
        for t in themes
    )
    sections = "".join(_section(t) for t in themes)
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Estran : galerie des thèmes</title>
<style>{STYLE_COMMUN}
{feuilles}</style>
</head>
<body>
<header class="entete">
  <h1>Galerie des thèmes d'Estran</h1>
  <p>{len(themes)} thèmes livrés, tous vérifiés automatiquement : contrastes RGAA (4,5:1 pour le
  texte, 3:1 pour les composants et graphiques), tailles minimales, focus visible, séries de
  graphiques distinctes. Naviguez au clavier pour voir le focus de chaque thème. Les préférences
  du système (contraste élevé, couleurs forcées, animations réduites) s'appliquent aussi ici.</p>
</header>
<main>
<div class="grille">{sections}
</div>
{_palettes_daltonisme()}
</main>
</body>
</html>
"""
