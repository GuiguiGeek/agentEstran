"""Validateur et correction automatique (EF-THM-06, ET-THM-03)."""

from estran.themes.catalogue import Catalogue
from estran.themes.couleurs import contraste
from estran.themes.jetons import Jeton, couleur, dimension_px
from estran.themes.validateur import corriger, verifier

BASE = Catalogue(plugins=False).theme("estran-clair").jetons


def _avec(**changements: Jeton) -> dict[str, Jeton]:
    jetons = dict(BASE)
    jetons.update({j.chemin: j for j in changements.values()})
    return jetons


def test_contraste_insuffisant_signale_puis_corrige() -> None:
    jetons = _avec(t=Jeton("couleur.texte-attenue", "color", "#b0b0b0"))
    rapport = verifier(jetons)
    assert not rapport.conforme
    assert {c.regle for c in rapport.erreurs} == {"THM-CONTRASTE"}
    corriges, initial = corriger(jetons)
    assert not initial.conforme
    assert verifier(corriges).conforme
    nouvelle = couleur(corriges["couleur.texte-attenue"])
    assert contraste(nouvelle, couleur(BASE["couleur.surface-relevee"])) >= 4.5


def test_tailles_et_focus_trop_petits_corriges() -> None:
    jetons = _avec(
        a=Jeton("typographie.taille-base", "dimension", {"value": 12, "unit": "px"}),
        b=Jeton("focus.epaisseur", "dimension", {"value": 1, "unit": "px"}),
        c=Jeton("cible.taille-min", "dimension", {"value": 16, "unit": "px"}),
        d=Jeton("focus.style", "strokeStyle", "dotted"),
    )
    regles = {c.jeton for c in verifier(jetons).erreurs}
    assert regles == {
        "typographie.taille-base",
        "focus.epaisseur",
        "cible.taille-min",
        "focus.style",
    }
    corriges, _ = corriger(jetons)
    assert dimension_px(corriges["typographie.taille-base"]) == 16
    assert dimension_px(corriges["focus.epaisseur"]) == 2
    assert verifier(corriges).conforme


def test_series_trop_proches_signalees() -> None:
    jetons = _avec(s=Jeton("graphique.serie-2", "color", "#0c6c79"))
    assert any(c.regle == "THM-GRAPHIQUE" for c in verifier(jetons).erreurs)


def test_jeton_manquant_signale() -> None:
    jetons = dict(BASE)
    del jetons["couleur.focus"]
    rapport = verifier(jetons)
    assert [c.jeton for c in rapport.erreurs] == ["couleur.focus"]


def test_decoration_dangereuse_signalee() -> None:
    rapport = verifier(BASE, {"fond": "url(https://exemple.org/x.png)"})
    assert [c.regle for c in rapport.erreurs] == ["THM-SECURITE"]


def test_animation_longue_est_un_simple_avertissement() -> None:
    jetons = _avec(a=Jeton("animation.duree-longue", "duration", {"value": 2, "unit": "s"}))
    rapport = verifier(jetons)
    assert rapport.conforme
    assert [c.regle for c in rapport.constats] == ["THM-ANIMATION"]
