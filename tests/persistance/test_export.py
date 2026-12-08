"""Fondations de l'export Git : déterminisme (ET-VER-01) et incrémental (ET-SAV-02)."""

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from estran.persistance.export import (
    ecrire_si_different,
    json_canonique,
    jsonl_canonique,
    ligne,
    lignes,
    lignes_modifiees,
)
from estran.persistance.schema.agent import Carte, Projet
from estran.persistance.schema.socle import VERSION_SCHEMA_AGENT, maintenant


def _projet_et_carte(session: Session) -> Carte:
    projet = Projet(nom="Estran", dossiers_autorises=["/b", "/a"])
    session.add(projet)
    session.flush()
    carte = Carte(projet_id=projet.id, titre="Écrire la persistance", criteres=["tests verts"])
    session.add(carte)
    session.commit()
    return carte


def test_ligne_contient_les_colonnes_obligatoires(session_agent: Session) -> None:
    carte = _projet_et_carte(session_agent)
    donnees = ligne(carte)
    assert {"id", "cree_le", "modifie_le", "version_schema"} <= set(donnees)
    assert donnees["version_schema"] == VERSION_SCHEMA_AGENT
    assert donnees["cree_le"].endswith("Z")


def test_et_ver_01_meme_etat_memes_octets(session_agent: Session) -> None:
    _projet_et_carte(session_agent)
    premier = jsonl_canonique(lignes(session_agent, Carte))
    session_agent.expire_all()
    second = jsonl_canonique(reversed(lignes(session_agent, Carte)))
    assert premier == second
    assert premier.endswith("\n") and "\r" not in premier
    assert "Écrire" in premier  # UTF-8 lisible, pas d'échappement \u


def test_et_ver_01_json_canonique() -> None:
    assert json_canonique({"b": 1, "a": "é"}) == '{\n  "a": "é",\n  "b": 1\n}\n'
    with pytest.raises(ValueError):
        json_canonique({"x": float("nan")})


def test_jsonl_trie_par_id() -> None:
    assert jsonl_canonique([{"id": "B"}, {"id": "A"}]) == '{"id":"A"}\n{"id":"B"}\n'


def test_et_sav_02_seules_les_entites_modifiees(session_agent: Session) -> None:
    carte = _projet_et_carte(session_agent)
    time.sleep(0.05)  # horloge à paliers sous Windows
    repere = maintenant()
    assert lignes_modifiees(session_agent, Carte, repere) == []

    carte.titre = "Persistance relue"
    session_agent.commit()
    modifiees = lignes_modifiees(session_agent, Carte, repere)
    assert [m["titre"] for m in modifiees] == ["Persistance relue"]
    assert lignes_modifiees(session_agent, Projet, repere) == []
    assert len(lignes_modifiees(session_agent, Projet, None)) == 1


def test_dates_toujours_utc(session_agent: Session) -> None:
    carte = _projet_et_carte(session_agent)
    paris = datetime(2026, 12, 8, 22, 0, tzinfo=timezone(timedelta(hours=1)))
    carte.echeance = paris
    session_agent.commit()
    session_agent.expire_all()
    assert ligne(carte)["echeance"] == "2026-12-08T21:00:00.000000Z"

    carte.echeance = datetime(2026, 12, 8)  # sans fuseau
    with pytest.raises(Exception, match="fuseau"):
        session_agent.commit()


def test_ecriture_seulement_si_le_contenu_change(tmp_path: Path) -> None:
    cible = tmp_path / "agents" / "a" / "kanban" / "x.json"
    assert ecrire_si_different(cible, "a\r\nb\n")
    assert cible.read_bytes() == b"a\nb\n"
    assert not ecrire_si_different(cible, "a\nb\n")
    assert ecrire_si_different(cible, "c\n")
    assert [p.name for p in cible.parent.iterdir()] == ["x.json"]
