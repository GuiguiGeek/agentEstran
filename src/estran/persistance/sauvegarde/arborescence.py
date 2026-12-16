"""Où chaque ligne de chaque table est rangée dans le dépôt d'état (section 5.4).

::

    etat-estran/
      manifest.yaml                    version du format, machine, date, empreintes
      config/                          configuration sans secrets (YAML)
      agents/<agent>/
        kanban/projets.jsonl
        kanban/cartes/<id>.json        une carte par fichier
        kanban/dependances.jsonl
        kanban/epopees.jsonl           épopées (statut calculé, jamais stocké) ; leurs
        kanban/epopees_dependances.jsonl  dépendances
        boucles/<AAAA-MM>/<table>.jsonl  boucles, tours, actions, approbations, par mois
        reprise/<AAAA-MM>.jsonl        points de reprise des boucles
        objets.jsonl                   index des objets (le contenu est sous assets/, archive/)
        donnees/<table>.jsonl          toute table des lots suivants sans règle propre
        instance.lock                  verrou d'instance (ET-SAV-05), hors export
      commun/agents.jsonl              annuaire des agents
      commun/competences/<id>.json     une version de compétence par fichier (ADR 0030)
      commun/<table>.jsonl
      assets/sha256/ab/cdef…           objets de nature « asset » (pointeurs Git LFS)
      archive/sha256/ab/cdef…          tous les autres objets (pointeurs Git LFS)

Le mois d'une ligne est celui de sa création : il ne change jamais, une ligne ne change donc
jamais de fichier. Les tables inconnues (lots suivants) sont exportées quand même : la
restauration doit rendre l'état exact.
"""

from __future__ import annotations

from dataclasses import dataclass

PREFIXE_COMMUN = "commun"
PREFIXE_AGENTS = "agents"

#: Tables jamais exportées : la révision de schéma va au manifeste ; la liste des points de
#: sauvegarde est l'historique du dépôt lui-même, elle survit donc à une restauration.
TABLES_EXCLUES = frozenset({"alembic_version"})
TABLES_EXCLUES_COMMUN = frozenset({"point_sauvegarde"})

#: Tables d'agent rangées par mois sous ``boucles/``.
TABLES_HISTORIQUE = frozenset({"boucle", "tour", "action", "approbation"})

#: Tables du curateur (file de validation, deltas différés, trace des écritures).
TABLES_CURATION = frozenset({"demande_validation", "delta_curation", "ecriture_curation"})

NATURE_ASSET = "asset"


@dataclass(frozen=True)
class Emplacement:
    """Fichier d'une ligne, relatif au dépôt, et sa forme : un objet JSON ou des JSON Lines."""

    chemin: str
    unique: bool = False


def prefixe_agent(nom: str) -> str:
    return f"{PREFIXE_AGENTS}/{nom}"


def table_exportee(prefixe: str, table: str) -> bool:
    if table in TABLES_EXCLUES or table.startswith("sqlite_"):
        return False
    return not (prefixe == PREFIXE_COMMUN and table in TABLES_EXCLUES_COMMUN)


def emplacement(prefixe: str, table: str, id_ligne: str | None, cree_le: str | None) -> Emplacement:
    """Fichier où ranger la ligne ``id_ligne`` de ``table`` dans la base ``prefixe``."""
    if prefixe == PREFIXE_COMMUN:
        if table == "competence" and id_ligne:
            # Étape 2.6 (ADR 0030) : une version de compétence par fichier ; son champ
            # ``contenu`` est le Markdown complet.
            return Emplacement(f"{prefixe}/competences/{id_ligne}.json", unique=True)
        nom = "agents" if table == "agent" else table
        return Emplacement(f"{prefixe}/{nom}.jsonl")
    mois = (cree_le or "0000-00")[:7]
    if table == "carte" and id_ligne:
        return Emplacement(f"{prefixe}/kanban/cartes/{id_ligne}.json", unique=True)
    if table == "projet":
        return Emplacement(f"{prefixe}/kanban/projets.jsonl")
    if table == "dependance":
        return Emplacement(f"{prefixe}/kanban/dependances.jsonl")
    if table == "epopee":
        return Emplacement(f"{prefixe}/kanban/epopees.jsonl")
    if table == "epopee_dependance":
        return Emplacement(f"{prefixe}/kanban/epopees_dependances.jsonl")
    if table in TABLES_HISTORIQUE:
        return Emplacement(f"{prefixe}/boucles/{mois}/{table}.jsonl")
    if table == "point_reprise":
        return Emplacement(f"{prefixe}/reprise/{mois}.jsonl")
    if table == "objet":
        return Emplacement(f"{prefixe}/objets.jsonl")
    # Lot 2 (ADR 0016) : bible par mois, mémoire et file du curateur à part.
    if table == "entree_bible":
        return Emplacement(f"{prefixe}/bible/{mois}.jsonl")
    if table == "souvenir":
        return Emplacement(f"{prefixe}/memoire/souvenirs.jsonl")
    if table in TABLES_CURATION:
        return Emplacement(f"{prefixe}/memoire/curation/{table}.jsonl")
    return Emplacement(f"{prefixe}/donnees/{table}.jsonl")


def chemin_objet(empreinte: str, nature: str) -> str:
    """Pointeur LFS d'un objet du magasin dans le dépôt."""
    dossier = "assets" if nature == NATURE_ASSET else "archive"
    return f"{dossier}/sha256/{empreinte[:2]}/{empreinte[2:]}"
