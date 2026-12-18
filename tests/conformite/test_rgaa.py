"""Audit RGAA 4.1.2 et déclaration d'accessibilité (EF-ACC-10, ET-ACC-04, ADR 0051).

La grille est tenue à jour à la main ; ce test vérifie qu'elle est complète, que ses preuves
automatiques existent, que la déclaration et la page « Accessibilité » en reprennent les
chiffres, et garde les constats « non applicable » ou « conforme » qu'un contrôle statique
du code peut tenir : une régression fait échouer la CI au lieu de rendre la grille fausse.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

RACINE = Path(__file__).resolve().parents[2]
GRILLE = RACINE / "docs/accessibilite/grille-rgaa-4.1.2.yaml"
DECLARATION = RACINE / "docs/accessibilite/declaration-accessibilite.md"
PAGE = RACINE / "ui/src/pages/Accessibilite.tsx"
SOURCES_UI = sorted((RACINE / "ui/src").rglob("*.tsx"))

# Nombre de critères par thématique du RGAA 4.1.2.
CRITERES_PAR_THEME = [9, 2, 3, 13, 8, 2, 5, 10, 4, 14, 13, 11, 12]
STATUTS = {"C", "NC", "NA", "AV"}


def grille() -> dict[str, Any]:
    donnees: dict[str, Any] = yaml.safe_load(GRILLE.read_text(encoding="utf-8"))
    return donnees


def comptes() -> Counter[str]:
    return Counter(c["statut"] for c in grille()["criteres"])


def sources() -> dict[Path, str]:
    return {p: p.read_text(encoding="utf-8") for p in SOURCES_UI}


def test_ef_acc_10_grille_complete_et_preuves_existantes() -> None:
    criteres = grille()["criteres"]
    attendus = [f"{t}.{c}" for t, n in enumerate(CRITERES_PAR_THEME, 1) for c in range(1, n + 1)]
    assert [c["id"] for c in criteres] == attendus
    assert len(criteres) == 106
    for c in criteres:
        assert c["statut"] in STATUTS, c["id"]
        assert c["constat"].strip(), c["id"]
        if c["statut"] == "NC":
            assert c.get("correction", "").strip(), f"{c['id']} : correction prévue manquante"
        for preuve in c.get("tests", []):
            fichier, _, extrait = preuve.partition("::")
            chemin = RACINE / fichier
            assert chemin.is_file(), f"{c['id']} : {fichier} introuvable"
            if extrait:
                assert extrait in chemin.read_text(encoding="utf-8"), f"{c['id']} : {preuve}"


def test_ef_acc_10_declaration_et_page_reprennent_la_grille() -> None:
    n = comptes()
    texte = DECLARATION.read_text(encoding="utf-8")
    for nombre, libelle in ((n["C"], "conforme"), (n["NC"], "non conforme"),
                            (n["NA"], "non applicable"), (n["AV"], "à vérifier")):  # fmt: skip
        assert re.search(rf"^- {nombre} critères? {libelle}s?\b", texte, re.MULTILINE), libelle
    page = PAGE.read_text(encoding="utf-8")
    for cle, nombre in (("conformes", n["C"]), ("nonConformes", n["NC"]),
                        ("nonApplicables", n["NA"]), ("aVerifier", n["AV"])):  # fmt: skip
        assert re.search(rf"\b{cle}: {nombre},", page), cle
    # Les critères à vérifier sont nommés dans la déclaration.
    for c in grille()["criteres"]:
        if c["statut"] == "AV":
            assert re.search(rf"\b{re.escape(c['id'])}\b", texte), c["id"]
    # Pas de mention de conformité revendiquée tant que l'audit n'est pas fini.
    etat = re.search(r'ETAT_CONFORMITE = "([^"]+)"', page)
    assert etat is not None
    assert f"État : **{etat.group(1)}**" in texte
    if n["AV"] or n["NC"]:
        assert "totalement conforme" not in etat.group(1)
        assert "totalement conforme**" not in texte
    if n["AV"]:
        assert "en cours" in etat.group(1)


def test_rgaa_1_2_toiles_masquees() -> None:
    for chemin, texte in sources().items():
        for balise in re.findall(r"<canvas\b[^>]*>", texte, re.DOTALL):
            assert 'aria-hidden="true"' in balise, chemin


def test_rgaa_na_sans_cadre_ni_media() -> None:
    """Garde des critères non applicables : images texte, cadres, médias (1.8, 2, 4)."""
    interdits = re.compile(r"<(img|iframe|frame|video|audio|object|embed)\b", re.IGNORECASE)
    for chemin, texte in sources().items():
        if chemin.name == "Fichiers.tsx":
            # Seule exception : l'aperçu d'une image produite par un agent (ADR 0084), nommée
            # par son fichier ; ce n'est pas une image de l'interface.
            balises = re.findall(r"<img\b[^>]*>", texte)
            assert len(balises) == 1 and "alt={`Aperçu de ${nom}`}" in balises[0], balises
            texte = texte.replace(balises[0], "")
        if chemin.name == "Telephone.tsx":
            # QR code de l'adresse ou du lien de connexion (ADR 0097) : alternative qui le
            # nomme, adresse aussi écrite dans la légende (figcaption).
            balises = re.findall(r"<img\b[^>]*>", texte, re.DOTALL)
            assert len(balises) == 1 and "alt={`QR code de ${texte}`}" in balises[0], balises
            assert "<figcaption" in texte
            texte = texte.replace(balises[0], "")
        assert not interdits.search(texte), f"{chemin} : refaire l'audit des thèmes 1, 2 et 4"


def test_rgaa_5_tableaux_de_donnees() -> None:
    trouves = 0
    for chemin, texte in sources().items():
        for tableau in re.findall(r"<table\b.*?</table>", texte, re.DOTALL):
            trouves += 1
            assert "<caption" in tableau, f"{chemin} : tableau sans titre (5.4)"
            for th in re.findall(r"<th\b[^>]*>", tableau):
                assert "scope=" in th, f"{chemin} : en-tête sans scope (5.6, 5.7)"
            # Tableaux simples seulement : sinon, résumé exigé (5.1).
            assert not re.search(r"\b(rowSpan|colSpan|headers)=", tableau), chemin
    assert trouves >= 3


def test_rgaa_liens_nouvel_onglet_annonces() -> None:
    for chemin, texte in sources().items():
        assert "window.open" not in texte, chemin
        for lien in re.findall(r"<a\b[^>]*target=\"_blank\".*?</a>", texte, re.DOTALL):
            assert "nouvel onglet" in lien, f"{chemin} : nouvel onglet non annoncé"


def test_rgaa_8_elements_obligatoires() -> None:
    index = (RACINE / "ui/index.html").read_text(encoding="utf-8")
    assert index.lower().startswith("<!doctype html>")
    assert '<html lang="fr">' in index
    assert re.search(r"<title>[^<]+</title>", index)
    app = (RACINE / "ui/src/App.tsx").read_text(encoding="utf-8")
    assert "document.title = `${titrePage} – Estran`" in app


def test_rgaa_12_zones_et_evitement() -> None:
    for fichier in ("ui/src/App.tsx", "ui/src/assistant/Assistant.tsx"):
        texte = (RACINE / fichier).read_text(encoding="utf-8")
        assert '<a className="evitement" href="#contenu">' in texte
        for zone in ("<header", "<nav aria-label=", '<main id="contenu"'):
            assert zone in texte, f"{fichier} : {zone}"
    assert "<footer" in (RACINE / "ui/src/App.tsx").read_text(encoding="utf-8")
    for chemin, texte in sources().items():
        assert not re.search(r"tabIndex=\{[1-9]", texte), f"{chemin} : tabindex positif (12.8)"


def test_rgaa_12_10_aucun_raccourci() -> None:
    """Pas de raccourci d'une touche (12.10) ni de geste complexe (13.10)."""
    permises = {"Escape", "Enter", "Tab", " ", "ArrowUp", "ArrowDown", "ArrowLeft",
                "ArrowRight", "Home", "End", "PageUp", "PageDown"}  # fmt: skip
    for chemin, texte in sources().items():
        for touche in re.findall(r"\.key === \"([^\"]*)\"", texte):
            assert touche in permises, f"{chemin} : raccourci « {touche} »"
        assert not re.search(r"accessKey|draggable|onDrag|useDrag|onTouchMove", texte), chemin
