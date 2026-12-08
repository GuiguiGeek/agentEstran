"""ET-SEC-02 : masquage des secrets connus et des motifs de clés."""

from estran.core.masquage import REMPLACEMENT, Masqueur


def test_valeurs_connues_masquees_la_plus_longue_d_abord() -> None:
    m = Masqueur(["motdepasse-court", "motdepasse-court-et-long"])
    assert m.texte("x motdepasse-court-et-long y") == f"x {REMPLACEMENT} y"
    assert m.texte("motdepasse-court") == REMPLACEMENT


def test_valeurs_trop_courtes_ignorees() -> None:
    assert Masqueur(["abc"]).texte("abc") == "abc"


def test_motifs_de_cles() -> None:
    m = Masqueur()
    for cle in (
        "sk-ant-api03-" + "a" * 40,
        "sk-proj-" + "b" * 40,
        "ghp_" + "c" * 36,
        "AKIA" + "D" * 16,
        "123456789:" + "e" * 35,
    ):
        assert m.texte(f"clé={cle} fin") == f"clé={REMPLACEMENT} fin", cle


def test_valeurs_imbriquees() -> None:
    m = Masqueur(["secret-du-coffre"])
    assert m.valeur({"a": ["secret-du-coffre", 3], "b": {"c": "ok"}}) == {
        "a": [REMPLACEMENT, 3],
        "b": {"c": "ok"},
    }


def test_texte_ordinaire_intact() -> None:
    texte = "La boucle 12 a lu 3 fichiers dans src/estran en 120 ms."
    assert Masqueur().texte(texte) == texte
