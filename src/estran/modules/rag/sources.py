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
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    type: Literal["dossier", "depot", "web", "email"]
    #: Dossier, adresse du dépôt, pages de départ du site, ou serveur IMAP (``imaps://hote``).
    cible: str | list[str]
    branche: str | None = None
    profondeur: int | None = Field(default=None, ge=0)
    pages_max: int | None = Field(default=None, ge=1)
    #: E-mail (EF-RAG-02) : identifiant IMAP, nom du secret du mot de passe dans le coffre,
    #: boîtes lues et fenêtre en jours (``null`` : tout).
    utilisateur: str | None = None
    secret: str | None = None
    boites: list[str] | None = None
    jours: int | None = Field(default=None, ge=1)
    #: Réindexation automatique (EF-RAG-03) : minutes entre deux passages ; ``null`` : la
    #: valeur par défaut du type (fichiers et dépôts 5, e-mail 60, web 1440 soit chaque jour).
    intervalle_minutes: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _email_complet(self) -> Source:
        if self.type == "email" and not (self.utilisateur and self.secret):
            raise ValueError("une source e-mail demande « utilisateur » et « secret »")
        return self

    @property
    def intervalle(self) -> int:
        """Minutes entre deux réindexations automatiques (EF-RAG-03)."""
        if self.intervalle_minutes is not None:
            return self.intervalle_minutes
        return {"dossier": 5, "depot": 5, "email": 60, "web": 1440}[self.type]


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
    _ecrire(dossier_config, FichierSources(sources=[*autres, source]))


def _ecrire(dossier_config: Path, contenu: FichierSources) -> None:
    corps = yaml.safe_dump(
        contenu.model_dump(mode="json", exclude_none=True), allow_unicode=True, sort_keys=False
    )
    dossier_config.mkdir(parents=True, exist_ok=True)
    chemin = dossier_config / NOM_FICHIER
    provisoire = chemin.with_name(chemin.name + ".tmp")
    provisoire.write_text(ENTETE + corps, encoding="utf-8", newline="\n")
    provisoire.replace(chemin)


def retirer(dossier_config: Path, agent: str, nom: str) -> bool:
    """Retire la source ``(agent, nom)`` de ``sources.yaml`` ; ``False`` si elle n'y était pas."""
    fichier = charger(dossier_config)
    autres = [s for s in fichier.sources if (s.agent, s.nom) != (agent, nom)]
    if len(autres) == len(fichier.sources):
        return False
    _ecrire(dossier_config, FichierSources(sources=autres))
    return True


def connecteur_pour(
    source: Source,
    dossier_agent: Path,
    lire_secret: Callable[[str], str | None] | None = None,
) -> Any:
    """Connecteur d'une source déclarée (dossier, dépôt, site ou boîte e-mail)."""
    from estran.modules.rag.connecteurs import ConnecteurDepotGit, ConnecteurDossier

    if source.type == "dossier":
        chemin = Path(str(source.cible)).expanduser()
        if not chemin.is_dir():
            raise FileNotFoundError(f"dossier introuvable : {chemin}")
        return ConnecteurDossier(chemin)
    if source.type == "depot":
        copie = dossier_agent / "sources" / source.nom
        return ConnecteurDepotGit(str(source.cible), copie, source.branche)
    if source.type == "email":
        from estran.modules.rag.connecteurs_email import ConnecteurEmail

        if lire_secret is None:
            from estran.modules.coffre import lire_secret as lire_du_coffre

            lire_secret = lire_du_coffre
        nom_secret = str(source.secret)
        lecteur = lire_secret
        return ConnecteurEmail(
            str(source.cible),
            str(source.utilisateur),
            lambda: lecteur(nom_secret),
            boites=tuple(source.boites or ["INBOX"]),
            jours=source.jours if source.jours is not None else 365,
        )
    from estran.modules.rag.web import ConnecteurWeb

    pages = [source.cible] if isinstance(source.cible, str) else source.cible
    return ConnecteurWeb(
        pages,
        profondeur_max=source.profondeur if source.profondeur is not None else 2,
        pages_max=source.pages_max or 200,
    )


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
    from estran.modules.rag.embedding import (
        E5_SMALL_INT8,
        dossier_modele,
        embedder_onnx_partage,
        modele_present,
    )
    from estran.modules.rag.file_embedding import FileEmbedding
    from estran.modules.rag.pipeline import MoteurRag

    bilan = BilanReconstruction()
    dossier = dossier_modele(racine)
    if not modele_present(E5_SMALL_INT8, dossier):
        bilan.erreurs.append(
            "Modèle d'embedding absent : lancez « estran rag modele telecharger », puis "
            "« estran rag reconstruire »."
        )
        return bilan
    onnx = embedder_onnx_partage(dossier)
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
            try:
                connecteur = connecteur_pour(source, base)
                resultat = await moteur.indexer(source.nom, connecteur)
                bilan.sources[cle] = f"{resultat.portions_nouvelles} portions indexées"
            except Exception as exc:
                bilan.erreurs.append(f"{cle} : {exc}")
    return bilan
