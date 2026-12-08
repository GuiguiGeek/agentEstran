"""Découpage par structure et extraction (étape 3.1, EF-RAG-04)."""

from __future__ import annotations

import pytest

from estran.modules.rag.decoupage import (
    DecoupeurStructure,
    empreinte,
    estimer_tokens,
    identifiant_portion,
    type_document_pour,
)
from estran.modules.rag.extraction import decoder, html_vers_markdown

LONG = " ".join(f"Phrase numéro {i} sur le thème de l'estran et des marées." for i in range(200))


def test_un_titre_ouvre_une_portion_et_le_chemin_de_titres_est_garde() -> None:
    doc = (
        "# Estran\n\nIntro.\n\n## Marées\n\nLa mer monte.\n\n### Vives-eaux\n\n"
        "Coefficient fort.\n\n## Faune\n\nDes crabes."
    )
    portions = DecoupeurStructure().decouper(doc, "markdown", "notes", "estran.md")
    assert [p.titres for p in portions] == [
        ["Estran"],
        ["Estran", "Marées"],
        ["Estran", "Marées", "Vives-eaux"],
        ["Estran", "Faune"],
    ]
    assert portions[1].texte.startswith("## Marées")
    assert [p.position for p in portions] == [0, 1, 2, 3]
    assert all(p.source == "notes" and p.chemin == "estran.md" for p in portions)


def test_taille_cible_et_recouvrement() -> None:
    decoupeur = DecoupeurStructure(taille_cible=100, recouvrement=20)
    portions = decoupeur.decouper(LONG, "texte")
    assert len(portions) > 5
    assert all(estimer_tokens(p.texte) <= 100 + 20 + 5 for p in portions)
    # La portion suivante reprend la fin de la précédente.
    debut = " ".join(portions[1].texte.split()[:8])
    assert portions[0].texte.endswith(portions[1].texte[: portions[1].texte.index("marées.") + 7])
    assert debut in portions[0].texte


def test_un_bloc_de_code_ou_un_tableau_n_est_jamais_coupe() -> None:
    code = "```python\n" + "\n".join(f"x{i} = {i}" for i in range(300)) + "\n```"
    tableau = "| a | b |\n| --- | --- |\n" + "\n".join(f"| {i} | {i * 2} |" for i in range(200))
    doc = f"# Code\n\nAvant.\n\n{code}\n\nAprès.\n\n## Tableau\n\n{tableau}\n"
    portions = DecoupeurStructure(taille_cible=50, recouvrement=10).decouper(doc, "markdown")
    assert any(p.texte == code for p in portions)
    assert any(p.texte == tableau for p in portions)


def test_code_python_une_definition_par_portion() -> None:
    source = '''"""Module."""

import os


def un():
    return 1


@decorateur
async def deux():
    return 2


class Trois:
    x = 1

    def methode(self):
        return 3
'''
    portions = DecoupeurStructure().decouper(source, "python")
    titres = [p.titres for p in portions]
    assert ["un"] in titres and ["deux"] in titres and ["Trois"] in titres
    deux = next(p for p in portions if p.titres == ["deux"])
    assert deux.texte.startswith("@decorateur")


def test_classe_python_trop_longue_coupee_par_methode() -> None:
    methodes = "\n\n".join(
        f"    def m{i}(self):\n" + "\n".join(f"        a{j} = {j}" for j in range(20))
        for i in range(10)
    )
    source = f'class Grande:\n    """Doc."""\n\n{methodes}\n'
    portions = DecoupeurStructure(taille_cible=100, recouvrement=10).decouper(source, "python")
    assert ["Grande", "m3"] in [p.titres for p in portions]
    assert portions[0].titres == ["Grande"]


def test_python_invalide_retombe_sur_le_decoupage_generique() -> None:
    portions = DecoupeurStructure().decouper("def (:\n  pass\n\nx = 1\n", "python")
    assert len(portions) >= 1


def test_code_generique_coupe_aux_lignes_vides_de_premier_niveau() -> None:
    js = "function a() {\n  let x = 1;\n\n  return x;\n}\n\nfunction b() {\n  return '}';\n}\n"
    portions = DecoupeurStructure(taille_cible=20, recouvrement=0).decouper(js, "code")
    assert [p.texte.splitlines()[0] for p in portions] == ["function a() {", "function b() {"]


def test_identifiants_stables_et_empreintes() -> None:
    d = DecoupeurStructure()
    a = d.decouper("# T\n\nUn.\n\n# U\n\nDeux.", "markdown", "s", "f.md")
    b = d.decouper("# T\n\nUn modifié.\n\n# U\n\nDeux.", "markdown", "s", "f.md")
    assert [p.id for p in a] == [p.id for p in b]
    assert a[0].empreinte != b[0].empreinte and a[1].empreinte == b[1].empreinte
    assert a[0].id == identifiant_portion("s", "f.md", 0)
    assert a[1].empreinte == empreinte(a[1].texte)


def test_document_vide() -> None:
    assert DecoupeurStructure().decouper("  \n\n", "texte") == []


@pytest.mark.parametrize(
    ("chemin", "attendu"),
    [("a/B.MD", "markdown"), ("x.py", "python"), ("src\\main.rs", "code"), ("README", "texte"),
     ("image.png", None), ("page.html", "html"), ("conf.yaml", "texte")],
)  # fmt: skip
def test_type_document(chemin: str, attendu: str | None) -> None:
    assert type_document_pour(chemin) == attendu


def test_parametres_invalides() -> None:
    with pytest.raises(ValueError):
        DecoupeurStructure(taille_cible=10)
    with pytest.raises(ValueError):
        DecoupeurStructure(taille_cible=100, recouvrement=60)


def test_html_vers_markdown_garde_la_structure() -> None:
    html = """<html><head><title>x</title><style>p{}</style></head><body>
    <h1>Titre</h1><p>Un <b>paragraphe</b>.</p><script>alert(1)</script>
    <h2>Sous-titre</h2><ul><li>un</li><li>deux</li></ul>
    <table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
    <pre>code  indenté</pre></body></html>"""
    md = html_vers_markdown(html)
    assert "# Titre" in md and "## Sous-titre" in md and "- un" in md
    assert "| A | B |" in md and "| 1 | 2 |" in md
    assert "```\ncode  indenté\n```" in md
    assert "alert" not in md and "p{}" not in md
    portions = DecoupeurStructure().decouper(html, "html")
    assert next(p.titres for p in portions) == ["Titre"]


def test_decoder() -> None:
    assert decoder("é".encode()) == "é"
    assert decoder("é".encode("latin-1")) == "é"
    assert decoder(b"\x89PNG\x00\x00") is None
