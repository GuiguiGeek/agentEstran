"""Tests unitaires de encoder() et decoder() de la liaison superviseur/agents (issue 71)."""

from __future__ import annotations

from estran.core.liaison import TypeMessage, decoder, encoder


def test_encoder_renvoie_des_bytes_termines_par_saut_de_ligne() -> None:
    ligne = encoder(TypeMessage.BATTEMENT, a=1)
    assert isinstance(ligne, bytes)
    assert ligne.endswith(b"\n")


def test_aller_retour_encoder_decoder_fidele() -> None:
    message = decoder(encoder(TypeMessage.EVENEMENT, a=1))
    assert message is not None
    assert message["type"] == TypeMessage.EVENEMENT.value
    assert message["a"] == 1


def test_decoder_conserve_les_accents() -> None:
    message = decoder(encoder(TypeMessage.MESSAGE, texte="été"))
    assert message is not None
    assert message["texte"] == "été"


def test_decoder_accepte_une_chaine_comme_des_bytes() -> None:
    depuis_bytes = decoder(encoder(TypeMessage.CONFIG, statut="appliquee"))
    depuis_str = decoder(encoder(TypeMessage.CONFIG, statut="appliquee").decode("utf-8"))
    assert depuis_bytes == depuis_str
    assert depuis_str is not None
    assert depuis_str["type"] == TypeMessage.CONFIG.value
    assert depuis_str["statut"] == "appliquee"


def test_decoder_renvoie_none_sur_entrées_invalides() -> None:
    for entree in ["", "bonjour", "{pas du json", "[1, 2]", '{"type": "inconnu"}', '{"a": 1}']:
        assert decoder(entree) is None


def test_decoder_ignore_les_espaces_et_sauts_de_ligne_autour_du_json() -> None:
    attend = {"type": TypeMessage.REPRENDRE.value, "motif": "fin"}
    ligne = "  \n" + encoder(TypeMessage.REPRENDRE, motif="fin").decode("utf-8") + "\t \n"
    assert decoder(ligne) == attend
