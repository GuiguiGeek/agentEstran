"""Registre et affectations de test, partagés par les tests des modèles."""

from pathlib import Path

MODELES = """\
modeles:
  - nom: local
    fournisseur: compatible-openai
    identifiant: qwen3:8b
    point_acces: http://gpu.local:11434/v1
    fenetre: 32768
    sortie_max: 8192
    prix: { entree: 0, sortie: 0 }
    capacites: [outils]
    tokenizer: estimation
    repli: secours
  - nom: secours
    fournisseur: google
    identifiant: gemini-3.1-flash-lite
    fenetre: 1048576
    sortie_max: 65536
    prix: { entree: 0.25, sortie: 1.5, cache_lu: 0.025 }
    tokenizer: api
  - nom: fort
    fournisseur: anthropic
    identifiant: claude-opus-5-5
    secret: anthropic_cle
    fenetre: 1000000
    sortie_max: 128000
    prix: { entree: 4, sortie: 20, cache_lu: 0.2, cache_ecrit: 5 }
    capacites: [outils, thinking]
    tokenizer: api
    repli: local
"""

ROLES = """\
niveaux:
  leger: [local]
  standard: [fort, secours]
  expert: [fort]
roles:
  classement: local
  curateur: local
  compaction: local
  etiquetage: local
  validation: fort
  resume_forum: secours
agents:
  veilleur:
    niveaux:
      standard: [secours]
    roles:
      curateur: secours
"""


def ecrire(dossier: Path, modeles: str = MODELES, roles: str = ROLES) -> tuple[Path, Path]:
    fm, fr = dossier / "modeles.yaml", dossier / "roles.yaml"
    fm.write_text(modeles, encoding="utf-8")
    fr.write_text(roles, encoding="utf-8")
    return fm, fr
