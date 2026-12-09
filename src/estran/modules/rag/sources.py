"""Sources RAG déclarées et reconstruction des index (EF-MIG-01, ADR 0042).

Les index (``rag.db``, ``memoire_index.db``) ne sont pas sauvegardés : ils se reconstruisent.
Pour le RAG, il faut donc savoir *quoi* réindexer : chaque ``estran rag indexer`` inscrit sa
source dans ``config/sources.yaml``, qui part dans le dépôt d'état avec le reste de la
configuration. Après une migration, ses chemins sont réassociés comme les autres, puis
``estran rag reconstruire`` réindexe tout.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

NOM_FICHIER = "sources.yaml"
ENTETE = (
    "# Sources RAG des agents, inscrites par « estran rag indexer » (ADR 0042).\n"
    "# Sauvegardées avec la configuration ; « estran rag reconstruire » réindexe tout\n"
    "# après une migration ou une restauration.\n\n"
)


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str
    nom: str
    type: Literal["dossier", "depot", "web"]
    #: Dossier, adresse du dépôt, ou pages de départ du site.
    cible: str | list[str]
    branche: str | None = None
    profondeur: int | None = Field(default=None, ge=0)
    pages_max: int | None = Field(default=None, ge=1)


class FichierSources(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sources: list[Source] = Field(default_factory=list)


def charger(dossier_config: Path) -> FichierSources:
    try:
        donnees: Any = yaml.safe_load((dossier_config / NOM_FICHIER).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return FichierSources()
    return FichierSources.model_validate(donnees or {})


def inscrire(dossier_config: Path, source: Source) -> None:
    """Ajoute ou remplace la source ``(agent, nom)``."""
    fichier = charger(dossier_config)
    autres = [s for s in fichier.sources if (s.agent, s.nom) != (source.agent, source.nom)]
    contenu = FichierSources(sources=[*autres, source])
    corps = yaml.safe_dump(
        contenu.model_dump(mode="json", exclude_none=True), allow_unicode=True, sort_keys=False
    )
    dossier_config.mkdir(parents=True, exist_ok=True)
    chemin = dossier_config / NOM_FICHIER
    provisoire = chemin.with_name(chemin.name + ".tmp")
    provisoire.write_text(ENTETE + corps, encoding="utf-8", newline="\n")
    provisoire.replace(chemin)


@dataclass
class BilanReconstruction:
    souvenirs: dict[str, int] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    erreurs: list[str] = field(default_factory=list)


async def reconstruire(
    racine: Path,
    dossier_config: Path,
    agents: list[str],
    *,
    agent: str | None = None,
    signaler: Callable[[str], None] = lambda _: None,
) -> BilanReconstruction:
    """Revectorise la mémoire et réindexe les sources déclarées de chaque agent.

    Une source en erreur (dossier absent, dépôt injoignable) n'arrête pas les autres.
    """
    from estran.modules.memoire import MemoireSQLite
    from estran.modules.rag.connecteurs import ConnecteurDepotGit, ConnecteurDossier
    from estran.modules.rag.embedding import (
        E5_SMALL_INT8,
        EmbedderONNX,
        dossier_modele,
        modele_present,
    )
    from estran.modules.rag.file_embedding import FileEmbedding
    from estran.modules.rag.pipeline import MoteurRag
    from estran.modules.rag.web import ConnecteurWeb

    bilan = BilanReconstruction()
    dossier = dossier_modele(racine)
    if not modele_present(E5_SMALL_INT8, dossier):
        bilan.erreurs.append(
            "Modèle d'embedding absent : lancez « estran rag modele telecharger », puis "
            "« estran rag reconstruire »."
        )
        return bilan
    onnx = EmbedderONNX(dossier)
    onnx.charger()
    embedder = FileEmbedding.pour_racine(onnx, racine)
    sources = charger(dossier_config).sources
    for nom_agent in agents:
        if agent is not None and nom_agent != agent:
            continue
        base = racine / "agents" / nom_agent
        signaler(f"{nom_agent} : mémoire")
        memoire = MemoireSQLite(base / "agent.db", embedder=embedder)
        try:
            bilan.souvenirs[nom_agent] = await memoire.revectoriser()
        except Exception as exc:
            bilan.erreurs.append(f"{nom_agent} : mémoire non revectorisée ({exc})")
        finally:
            memoire.fermer()
        moteur = MoteurRag(base / "rag.db", embedder)
        for source in (s for s in sources if s.agent == nom_agent):
            cle = f"{nom_agent}/{source.nom}"
            signaler(f"{cle} : réindexation")
            connecteur: ConnecteurDossier | ConnecteurDepotGit | ConnecteurWeb
            try:
                if source.type == "dossier":
                    chemin = Path(str(source.cible)).expanduser()
                    if not chemin.is_dir():
                        raise FileNotFoundError(f"dossier introuvable : {chemin}")
                    connecteur = ConnecteurDossier(chemin)
                elif source.type == "depot":
                    copie = base / "sources" / source.nom
                    connecteur = ConnecteurDepotGit(str(source.cible), copie, source.branche)
                else:
                    pages = [source.cible] if isinstance(source.cible, str) else source.cible
                    connecteur = ConnecteurWeb(
                        pages,
                        profondeur_max=source.profondeur if source.profondeur is not None else 2,
                        pages_max=source.pages_max or 200,
                    )
                resultat = await moteur.indexer(source.nom, connecteur)
                bilan.sources[cle] = f"{resultat.portions_nouvelles} portions indexées"
            except Exception as exc:
                bilan.erreurs.append(f"{cle} : {exc}")
    return bilan
