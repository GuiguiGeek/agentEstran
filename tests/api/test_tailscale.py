"""Accès depuis le téléphone par Tailscale (ADR 0097) : pilotage de la commande ``tailscale``.

- lecture de l'état (absent, injoignable, connexion à faire, actif, HTTPS) ;
- publication ``serve`` dans le tailnet, jamais ``funnel`` ; refus si Funnel est ouvert, si
  le port 443 sert autre chose, si l'interface n'est pas protégée ;
- ne retire que ce qu'Estran a publié ; republie si le port a changé ;
- QR code en SVG.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from faux_tailscale import NOM, FauxTailscale

from estran.api.telephone import qr_svg
from estran.modules.plateforme.tailscale import (
    FICHIER,
    AccesTelephone,
    ClientTailscale,
    ErreurTailscale,
    cible_publiee,
    funnel_ouvert,
)


def _acces(tmp_path: Path, faux: FauxTailscale, **kw: Any) -> AccesTelephone:
    client = ClientTailscale(
        "tailscale", executer=faux, connecter=lambda a, d: "https://login.tailscale.com/a/xyz"
    )
    return AccesTelephone(tmp_path, client, **kw)


def test_etat_absent_sans_commande() -> None:
    client = ClientTailscale(trouver=lambda: None)
    assert client.etat().etat == "absent"
    with pytest.raises(ErreurTailscale, match="pas installé"):
        client.config_serve()


def test_etat_injoignable_si_sortie_illisible() -> None:
    def executer(arguments: Sequence[str], delai: float) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            list(arguments), 1, "", "failed to connect to local tailscaled"
        )

    etat = ClientTailscale("tailscale", executer=executer).etat()
    assert etat.etat == "injoignable" and etat.installe
    assert etat.detail is not None and "tailscaled" in etat.detail


def test_etat_actif_avec_https(tmp_path: Path) -> None:
    faux = FauxTailscale()
    etat = ClientTailscale("tailscale", executer=faux).etat()
    assert (etat.etat, etat.nom, etat.https, etat.tailnet) == ("actif", NOM, True, "marees")


def test_connexion_a_faire_donne_le_lien(tmp_path: Path) -> None:
    faux = FauxTailscale(backend="NeedsLogin")
    acces = _acces(tmp_path, faux)
    etat = acces.etat(8765, None)
    assert etat["tailscale"]["etat"] == "connexion"
    assert etat["tailscale"]["lien_connexion"] == "https://login.tailscale.com/a/abc"
    assert acces.connecter() == "https://login.tailscale.com/a/xyz"
    assert acces.lien_connexion == "https://login.tailscale.com/a/xyz"


def test_activer_publie_dans_le_tailnet_et_note(tmp_path: Path) -> None:
    faux = FauxTailscale()
    acces = _acces(tmp_path, faux)
    assert acces.activer(8765, None) == {"url": f"https://{NOM}/", "nom": NOM}
    assert ["serve", "--bg", "--yes", "--https=443", "http://127.0.0.1:8765"] in faux.commandes
    assert not any("funnel" in c for c in faux.commandes)
    note = json.loads((tmp_path / FICHIER).read_text("utf-8"))
    assert note["nom"] == NOM and note["port"] == 8765
    assert acces.nom_publie == NOM
    etat = acces.etat(8765, None)
    assert etat["publication"]["a_jour"] is True
    assert all(e["fait"] for e in etat["etapes"])
    # Relu par un nouveau processus.
    assert AccesTelephone(tmp_path, acces.client).nom_publie == NOM


def test_activer_refuse_sans_protection(tmp_path: Path) -> None:
    faux = FauxTailscale()
    with pytest.raises(ErreurTailscale, match="protégée"):
        _acces(tmp_path, faux).activer(8765, "Aucun mot de passe.")
    assert faux.commandes == []


def test_activer_refuse_sans_https(tmp_path: Path) -> None:
    faux = FauxTailscale(https=False)
    with pytest.raises(ErreurTailscale, match="HTTPS"):
        _acces(tmp_path, faux).activer(8765, None)
    assert not any(c[:2] == ["serve", "--bg"] for c in faux.commandes)


def test_activer_refuse_si_funnel_ouvert(tmp_path: Path) -> None:
    faux = FauxTailscale()
    faux.publier("http://127.0.0.1:8765", funnel=True)
    with pytest.raises(ErreurTailscale, match="Funnel"):
        _acces(tmp_path, faux).activer(8765, None)
    assert not (tmp_path / FICHIER).exists()


def test_activer_ne_remplace_pas_une_autre_publication(tmp_path: Path) -> None:
    faux = FauxTailscale()
    faux.publier("http://127.0.0.1:3000")
    with pytest.raises(ErreurTailscale, match="déjà autre chose"):
        _acces(tmp_path, faux).activer(8765, None)
    assert cible_publiee(faux.serve, NOM) == "http://127.0.0.1:3000"


def test_echec_de_serve_explique(tmp_path: Path) -> None:
    faux = FauxTailscale()
    faux.refuser_serve = "Access denied: serve config denied; use 'tailscale set --operator=$USER'"
    with pytest.raises(ErreurTailscale) as exc:
        _acces(tmp_path, faux).activer(8765, None)
    assert any("operator" in r for _, r in exc.value.causes)
    assert not (tmp_path / FICHIER).exists()


def test_retirer_seulement_sa_publication(tmp_path: Path) -> None:
    faux = FauxTailscale()
    acces = _acces(tmp_path, faux)
    acces.activer(8765, None)
    assert acces.retirer() == {"retiree": True, "laissee": False}
    assert faux.serve == {} and acces.nom_publie is None
    assert not (tmp_path / FICHIER).exists()
    assert acces.retirer() == {"retiree": False, "laissee": False}


def test_retirer_laisse_une_publication_modifiee(tmp_path: Path) -> None:
    faux = FauxTailscale()
    acces = _acces(tmp_path, faux)
    acces.activer(8765, None)
    faux.publier("http://127.0.0.1:3000")  # quelqu'un a changé la publication depuis
    assert acces.retirer() == {"retiree": False, "laissee": True}
    assert cible_publiee(faux.serve, NOM) == "http://127.0.0.1:3000"
    assert ["serve", "--yes", "--https=443", "off"] not in faux.commandes


def test_realigner_si_le_port_change(tmp_path: Path) -> None:
    faux = FauxTailscale()
    acces = _acces(tmp_path, faux)
    acces.activer(8765, None)
    assert acces.realigner(8765) is False
    assert acces.realigner(40123) is True
    assert cible_publiee(faux.serve, NOM) == "http://127.0.0.1:40123"
    # Publication modifiée hors d'Estran : on n'y touche pas.
    faux.publier("http://127.0.0.1:3000")
    assert acces.realigner(50000) is False
    assert cible_publiee(faux.serve, NOM) == "http://127.0.0.1:3000"


def test_comptes_admis(tmp_path: Path) -> None:
    faux = FauxTailscale()
    assert _acces(tmp_path, faux).compte_admis(None)
    acces = _acces(tmp_path, faux, comptes=["Moi@Exemple.fr"])
    assert acces.compte_admis("moi@exemple.fr")
    assert not acces.compte_admis("autre@exemple.fr")
    assert not acces.compte_admis(None)


def test_funnel_ouvert_et_cible() -> None:
    assert not funnel_ouvert({}, NOM)
    assert cible_publiee({}, NOM) is None
    config = {
        "Web": {f"{NOM}:443": {"Handlers": {"/": {"Path": "/srv"}}}},
        "AllowFunnel": {f"{NOM}:443": True},
    }
    assert funnel_ouvert(config, NOM)
    assert cible_publiee(config, NOM) == "(autre contenu)"


def test_qr_svg() -> None:
    svg = qr_svg(f"https://{NOM}/", "Adresse d'Estran").decode()
    assert svg.startswith("<svg") and "<title>" in svg and "<path" in svg
