"""Plan d'export des bases vers l'arborescence du dépôt d'état (ET-VER-01, ET-SAV-02).

Le plan est calculé entièrement en mémoire avant toute écriture : le scanner de secrets peut
ainsi bloquer l'export sans qu'aucun fichier n'ait été touché (ET-VER-04).

Export incrémental : pour chaque table, on lit seulement ``id`` et ``cree_le`` de toutes les
lignes (lecture d'index, peu coûteuse) pour savoir quel fichier contient quoi, puis on ne
relit en entier que les fichiers concernés :

- ceux qui contiennent une ligne créée ou modifiée depuis le point précédent (borne
  inclusive, voir ``export.lignes_modifiees``) ;
- ceux dont le nombre de lignes a changé (suppression) ou qui sont nouveaux.

Les fichiers que plus aucune ligne n'alimente sont supprimés. Si la révision de schéma d'une
base a changé depuis le point précédent, cette base est réexportée en entier : une migration
peut modifier des lignes sans toucher ``modifie_le``.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from estran.persistance.export import json_canonique, jsonl_canonique
from estran.persistance.sauvegarde import brut
from estran.persistance.sauvegarde.arborescence import (
    NATURE_ASSET,
    Emplacement,
    emplacement,
    table_exportee,
)
from estran.persistance.sauvegarde.manifeste import EntreeBase, EntreeFichier, Manifeste


@dataclass(frozen=True)
class SourceBase:
    """Une base à exporter : son préfixe dans le dépôt, son fichier, son type."""

    prefixe: str
    chemin: Path
    type: str


@dataclass(frozen=True)
class ObjetReference:
    empreinte: str
    nature: str
    taille: int


@dataclass
class PlanExport:
    ecritures: dict[str, str] = field(default_factory=dict)
    suppressions: set[str] = field(default_factory=set)
    fichiers: dict[str, EntreeFichier] = field(default_factory=dict)
    bases: dict[str, EntreeBase] = field(default_factory=dict)
    objets: dict[str, ObjetReference] = field(default_factory=dict)
    #: Bases réexportées entièrement (première fois, schéma changé, export complet demandé).
    completes: set[str] = field(default_factory=set)


def sha256_texte(texte: str) -> str:
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def _ligne_json(ligne: brut.Ligne) -> str:
    return json.dumps(ligne, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def _contenu(place: Emplacement, lignes: list[brut.Ligne]) -> str:
    if place.unique:
        if len(lignes) != 1:
            raise ValueError(f"{place.chemin} doit contenir une ligne, pas {len(lignes)}.")
        return json_canonique(lignes[0])
    return jsonl_canonique(lignes)


def _exporter_table(
    connexion: sqlite3.Connection,
    source: SourceBase,
    table: str,
    precedents: dict[str, EntreeFichier],
    depuis: str | None,
    plan: PlanExport,
) -> None:
    types = brut.colonnes(connexion, table)
    if "id" not in types:
        # Table sans identifiant : un seul fichier, toujours réécrit (aucune à ce jour).
        place = emplacement(source.prefixe, table, None, None)
        lignes = brut.lire_lignes(connexion, table)
        if lignes:
            # Pas d'id pour trier : on trie les lignes sérialisées elles-mêmes.
            contenu = "".join(sorted(_ligne_json(x) for x in lignes))
            plan.ecritures[place.chemin] = contenu
            plan.fichiers[place.chemin] = EntreeFichier(table, len(lignes), sha256_texte(contenu))
        return

    cree = '"cree_le"' if "cree_le" in types else "NULL"
    repartition: dict[Emplacement, list[str]] = defaultdict(list)
    for id_ligne, cree_le in connexion.execute(f'SELECT id, {cree} FROM "{table}"'):
        repartition[emplacement(source.prefixe, table, id_ligne, cree_le)].append(id_ligne)

    concernes: set[Emplacement]
    if depuis is None or "modifie_le" not in types:
        concernes = set(repartition)
    else:
        modifies = {
            r[0]
            for r in connexion.execute(f'SELECT id FROM "{table}" WHERE modifie_le >= ?', (depuis,))
        }
        concernes = {
            place
            for place, ids in repartition.items()
            if place.chemin not in precedents
            or precedents[place.chemin].lignes != len(ids)
            or precedents[place.chemin].table != table
            or not modifies.isdisjoint(ids)
        }

    for place, ids in repartition.items():
        if place in concernes:
            contenu = _contenu(place, brut.lire_lignes(connexion, table, ids))
            plan.ecritures[place.chemin] = contenu
            plan.fichiers[place.chemin] = EntreeFichier(table, len(ids), sha256_texte(contenu))
        else:
            plan.fichiers[place.chemin] = precedents[place.chemin]


def _objets(connexion: sqlite3.Connection, plan: PlanExport) -> None:
    if "objet" not in brut.tables(connexion):
        return
    for empreinte, nature, taille in connexion.execute(
        "SELECT empreinte, nature, taille FROM objet"
    ):
        connu = plan.objets.get(empreinte)
        if connu is None or nature == NATURE_ASSET:
            plan.objets[empreinte] = ObjetReference(empreinte, nature, int(taille))


def planifier(
    sources: list[SourceBase],
    precedent: Manifeste | None,
    depuis: str | None,
    *,
    complet: bool = False,
) -> PlanExport:
    """Calcule ce qu'il faut écrire et supprimer pour refléter ``sources`` dans le dépôt.

    ``precedent`` est le manifeste du point précédent, ``depuis`` sa date d'export (texte
    ISO 8601 UTC). Sans l'un ou l'autre, ou avec ``complet``, tout est réexporté.
    """
    plan = PlanExport()
    for source in sources:
        with brut.connexion_lecture(source.chemin) as connexion:
            revision = brut.revision(connexion)
            plan.bases[source.prefixe] = EntreeBase(source.type, revision)
            ancienne = precedent.bases.get(source.prefixe) if precedent else None
            precedents = precedent.fichiers_de(source.prefixe) if precedent else {}
            borne = depuis
            if complet or precedent is None or ancienne is None or ancienne.revision != revision:
                borne = None
                precedents = {}
                plan.completes.add(source.prefixe)
            for table in brut.tables(connexion):
                if table_exportee(source.prefixe, table):
                    _exporter_table(connexion, source, table, precedents, borne, plan)
            _objets(connexion, plan)

    if precedent is not None:
        plan.suppressions = set(precedent.fichiers) - set(plan.fichiers)
    return plan
