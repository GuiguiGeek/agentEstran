"""Catalogue des outils, configuration et garde des chemins (EF-OUT-01 à 07, ADR 0023).

- :class:`ConfigOutils` lit ``config/outils.yaml`` : dossiers autorisés (généraux et par
  projet), réseau du bac à sable, réglages web, serveurs MCP.
- :class:`CatalogueOutils` vérifie la fiche de chaque outil (nom, description, schéma des
  paramètres, catégories, plateformes) et ne garde que ceux de la plateforme courante.
- :class:`EspaceFichiers` résout un chemin demandé par le modèle et refuse tout ce qui sort
  des dossiers autorisés, liens symboliques compris (ET-SBX-03).
- :func:`baliser` place un contenu externe dans une balise de données (ET-SEC-04).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from estran.core.yaml_source import lire_yaml, valider
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.interfaces.outils import Outil
from estran.interfaces.types import CategorieAction

__all__ = [
    "PLATEFORMES",
    "ConfigBac",
    "ConfigOutils",
    "ConfigWeb",
    "DepotGit",
    "DossierAutorise",
    "EspaceFichiers",
    "FicheOutil",
    "LimitesBac",
    "PorteeOutils",
    "Racine",
    "ServeurMcp",
    "baliser",
    "charger_config_outils",
    "nom_sur",
    "valider_description",
]

#: Plateformes qu'un outil peut déclarer ; ``*`` = toutes.
PLATEFORMES = ("windows", "macos", "linux", "raspberrypi")

#: Image du bac à sable conteneur : multi-architecture (amd64, arm64…), épinglée par
#: empreinte d'index (ET-SBX-04). Python 3.12 « slim » officielle.
IMAGE_PAR_DEFAUT = (
    "docker.io/library/python:3.12-slim"
    "@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
)

#: Contrainte des fournisseurs (OpenAI, Anthropic, Gemini) sur les noms d'outils.
_NOM_OUTIL = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_DOMAINE = re.compile(
    r"^(\*\.)?[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$"
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _domaines(valeurs: list[str]) -> list[str]:
    normalises = []
    for valeur in valeurs:
        domaine = valeur.strip().lower().rstrip(".")
        if not _DOMAINE.match(domaine):
            raise ValueError(
                f"Domaine invalide : « {valeur} ». Attendu : exemple.org ou *.exemple.org."
            )
        normalises.append(domaine)
    return normalises


class DossierAutorise(_Strict):
    """Dossier que les outils de fichiers et le bac à sable peuvent voir (ET-SBX-03)."""

    chemin: Path
    #: Écriture permise (sinon lecture seule).
    ecriture: bool = False
    #: Nom du montage dans le bac à sable (``/dossiers/<nom>``) ; défaut : nom du dossier.
    nom: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")

    def nom_montage(self) -> str:
        return self.nom or nom_sur(self.chemin.expanduser().name or "racine")


class PorteeOutils(_Strict):
    """Ce qu'un projet ajoute : dossiers et domaines autorisés."""

    dossiers: list[DossierAutorise] = Field(default_factory=list)
    reseau: list[str] = Field(default_factory=list)

    _verifier_reseau = field_validator("reseau")(_domaines)


class LimitesBac(_Strict):
    """Limites de chaque exécution (ET-SBX-01)."""

    duree_s: float = Field(default=120, gt=0, le=86_400)
    memoire_mo: int = Field(default=1024, ge=32)
    cpu: float = Field(default=1.0, gt=0)
    disque_mo: int = Field(default=1024, ge=1)
    processus: int = Field(default=128, ge=1)
    #: Sortie standard et d'erreur gardées, chacune ; le reste est compté puis écarté.
    sortie_ko: int = Field(default=1024, ge=1)


Mecanisme = Literal["auto", "podman", "docker", "bubblewrap", "sandbox-exec", "wsl", "restreint"]


class ConfigBac(_Strict):
    #: ``auto`` choisit le meilleur mécanisme disponible (ADR 0024).
    mecanisme: Mecanisme = "auto"
    image: str = IMAGE_PAR_DEFAUT
    limites: LimitesBac = Field(default_factory=LimitesBac)
    #: Ports que le mandataire laisse joindre (domaines de la liste blanche seulement).
    ports: list[int] = Field(default_factory=lambda: [80, 443], min_length=1)

    @field_validator("ports")
    @classmethod
    def _ports_valides(cls, valeur: list[int]) -> list[int]:
        for port in valeur:
            if not 1 <= port <= 65535:
                raise ValueError(f"Port hors de 1-65535 : {port}")
        return sorted(set(valeur))

    @field_validator("image")
    @classmethod
    def _image_epinglee(cls, valeur: str) -> str:
        if not re.search(r"@sha256:[0-9a-f]{64}$", valeur):
            raise ValueError(
                "L'image doit être épinglée par empreinte (ET-SBX-04), par exemple "
                "docker.io/library/python:3.12-slim@sha256:<64 caractères hexadécimaux>."
            )
        return valeur


class ConfigWeb(_Strict):
    #: ``duckduckgo`` (sans clé ni compte) ou ``searxng`` (instance à soi, ``searxng_url``).
    moteur: Literal["duckduckgo", "searxng"] = "duckduckgo"
    searxng_url: str | None = None
    resultats_max: int = Field(default=8, ge=1, le=50)
    taille_page_max_ko: int = Field(default=2048, ge=16)
    delai_s: float = Field(default=30, gt=0)
    #: Adresses privées et locales refusées (l'API locale d'Estran en fait partie).
    bloquer_adresses_privees: bool = True


class ServeurMcp(_Strict):
    """Serveur MCP dont on expose une liste blanche d'outils (EF-OUT-04)."""

    actif: bool = True
    transport: Literal["stdio", "http"] = "stdio"
    #: stdio : programme et arguments, par exemple ``[npx, -y, "@scope/serveur"]``.
    commande: list[str] = Field(default_factory=list)
    #: http : adresse du point d'accès « Streamable HTTP ».
    url: str | None = None
    #: Variables d'environnement non secrètes.
    env: dict[str, str] = Field(default_factory=dict)
    #: Variables lues dans le coffre : ``VARIABLE: nom_du_secret`` (ET-SEC-03).
    secrets_env: dict[str, str] = Field(default_factory=dict)
    #: En-têtes HTTP lus dans le coffre : ``Authorization: nom_du_secret``. La valeur du
    #: secret est envoyée telle quelle (``Bearer …`` compris).
    secrets_entetes: dict[str, str] = Field(default_factory=dict)
    #: Liste blanche des outils exposés ; ``["*"]`` les expose tous. Vide : aucun.
    outils_exposes: list[str] = Field(default_factory=list)
    #: Catégories de tous ses outils ; absentes, ils sont traités comme à risque.
    categories: list[CategorieAction] | None = None
    #: Catégories propres à certains outils, prioritaires.
    categories_outils: dict[str, list[CategorieAction]] = Field(default_factory=dict)
    delai_s: float = Field(default=60, gt=0)

    @field_validator("url")
    @classmethod
    def _url(cls, valeur: str | None) -> str | None:
        if valeur is not None and not valeur.startswith(("http://", "https://")):
            raise ValueError("Adresse attendue en http:// ou https://.")
        return valeur

    def verifier(self, nom: str) -> None:
        if self.transport == "stdio" and not self.commande:
            raise ErreurConfiguration(f"Serveur MCP « {nom} » : « commande » est requise.")
        if self.transport == "http" and not self.url:
            raise ErreurConfiguration(f"Serveur MCP « {nom} » : « url » est requise.")


_URL_DEPOT = re.compile(r"^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/[A-Za-z0-9._~/-]+$")
_URL_GITHUB = re.compile(
    r"^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(\.git)?$"
)


class DepotGit(_Strict):
    """Dépôt git sur lequel les agents peuvent travailler (outils ``git_*``, ADR 0070).

    Les agents clonent, committent et poussent sur des branches ``estran/…`` seulement ;
    jamais sur la branche de base, jamais en forçant. Sur github.com, ``git_publier`` ouvre
    aussi la demande de fusion (pull request).
    """

    actif: bool = True
    #: Adresse HTTPS du dépôt, par exemple ``https://github.com/moi/projet``.
    url: str
    #: Secret du coffre : jeton d'accès limité à ce dépôt (GitHub : « fine-grained token »
    #: avec Contents et Pull requests en lecture-écriture). Absent : lecture seule (clone
    #: d'un dépôt public).
    secret: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    #: Branche de départ des travaux et cible des demandes de fusion.
    branche_base: str = Field(default="main", pattern=r"^[A-Za-z0-9._/-]{1,100}$")
    #: Projets du kanban autorisés ; vide = tous.
    projets: list[str] = Field(default_factory=list)
    #: Auteur des commits.
    auteur_nom: str = Field(default="Estran", min_length=1, max_length=100)
    auteur_email: str = Field(default="estran@localhost", pattern=r"^[^\s<>@]+@[^\s<>@]+$")
    #: Demandes de fusion ouvertes en brouillon (« draft »).
    brouillon: bool = False

    @field_validator("url")
    @classmethod
    def _url(cls, valeur: str) -> str:
        valeur = valeur.strip().rstrip("/")
        if not _URL_DEPOT.match(valeur) or ".." in valeur:
            raise ValueError(
                "Adresse HTTPS attendue, sans identifiants ni paramètres, par exemple "
                "https://github.com/moi/projet (le jeton va dans « secret »)."
            )
        return valeur

    @field_validator("branche_base")
    @classmethod
    def _base(cls, valeur: str) -> str:
        if valeur.startswith("estran/") or ".." in valeur or valeur.endswith((".lock", "/")):
            raise ValueError(f"Branche de base invalide : « {valeur} ».")
        return valeur

    def github(self) -> tuple[str, str] | None:
        """``(propriétaire, dépôt)`` si le dépôt est sur github.com."""
        trouve = _URL_GITHUB.match(self.url)
        return (trouve.group(1), trouve.group(2)) if trouve else None

    def permis(self, projet: str | None) -> bool:
        return self.actif and (not self.projets or (projet or "") in self.projets)


class ConfigOutils(_Strict):
    """Contenu de ``config/outils.yaml``."""

    version_format: Literal[1] = 1
    #: Dossiers autorisés à tous les projets.
    dossiers: list[DossierAutorise] = Field(default_factory=list)
    #: Domaines joignables depuis le bac à sable pour tous les projets (ET-SBX-02).
    reseau: list[str] = Field(default_factory=list)
    projets: dict[str, PorteeOutils] = Field(default_factory=dict)
    bac_a_sable: ConfigBac = Field(default_factory=ConfigBac)
    web: ConfigWeb = Field(default_factory=ConfigWeb)
    mcp: dict[str, ServeurMcp] = Field(default_factory=dict)
    #: Dépôts git des outils ``git_*`` (ADR 0070), par nom court.
    depots: dict[str, DepotGit] = Field(default_factory=dict)

    _verifier_reseau = field_validator("reseau")(_domaines)

    def model_post_init(self, __contexte: Any) -> None:
        for nom, serveur in self.mcp.items():
            if not re.match(r"^[A-Za-z0-9_-]{1,24}$", nom):
                raise ErreurConfiguration(
                    f"Nom de serveur MCP invalide : « {nom} » (lettres, chiffres, - et _)."
                )
            serveur.verifier(nom)
        for nom in self.depots:
            if not re.match(r"^[A-Za-z0-9_-]{1,40}$", nom):
                raise ErreurConfiguration(
                    f"Nom de dépôt invalide : « {nom} » (lettres, chiffres, - et _)."
                )
        for projet in [None, *self.projets]:
            noms = [d.nom_montage() for d in self.dossiers_projet(projet)]
            doublons = sorted({n for n in noms if noms.count(n) > 1 or n == "travail"})
            if doublons:
                raise ErreurConfiguration(
                    f"Noms de dossiers en double ou réservés ({', '.join(doublons)})"
                    + (f" pour le projet {projet}" if projet else "")
                    + " : donner un « nom » distinct à chacun (« travail » est réservé)."
                )

    def dossiers_projet(self, projet: str | None) -> list[DossierAutorise]:
        propres = self.projets[projet].dossiers if projet in self.projets else []
        return [*self.dossiers, *propres]

    def reseau_projet(self, projet: str | None) -> list[str]:
        propres = self.projets[projet].reseau if projet in self.projets else []
        return sorted({*self.reseau, *propres})


def charger_config_outils(fichier: Path) -> ConfigOutils:
    """Charge ``outils.yaml`` ; absent, aucun dossier ni serveur MCP n'est autorisé."""
    if not fichier.is_file():
        return ConfigOutils()
    try:
        return valider(lire_yaml(fichier), ConfigOutils)
    except ErreurConfiguration as exc:
        raise ErreurConfiguration(f"{fichier} : {exc}") from None


def nom_sur(texte: str) -> str:
    """Nom utilisable comme dossier sur toutes les plateformes."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", texte).strip(".") or "_"


# --- Catalogue --------------------------------------------------------------------------------


def valider_description(description: Mapping[str, Any]) -> list[str]:
    """Problèmes de la fiche d'un outil (EF-OUT-01) ; liste vide si elle est complète."""
    problemes: list[str] = []
    nom = description.get("nom")
    if not isinstance(nom, str) or not _NOM_OUTIL.match(nom):
        problemes.append(f"nom invalide : {nom!r} (1 à 64 caractères parmi A-Z a-z 0-9 _ -)")
    if not isinstance(description.get("description"), str) or not description["description"]:
        problemes.append("description manquante")
    parametres = description.get("parametres")
    if not isinstance(parametres, dict) or parametres.get("type") != "object":
        problemes.append("parametres : schéma JSON d'objet attendu ({'type': 'object', …})")
    categories = description.get("categories")
    if not isinstance(categories, list) or not categories:
        problemes.append("categories manquantes (ADR 0020)")
    else:
        inconnues = [c for c in categories if c not in set(CategorieAction)]
        if inconnues:
            problemes.append(f"catégories inconnues : {inconnues}")
    plateformes = description.get("plateformes")
    if not isinstance(plateformes, list) or not plateformes:
        problemes.append("plateformes manquantes (['*'] pour toutes)")
    else:
        inconnues = [p for p in plateformes if p != "*" and p not in PLATEFORMES]
        if inconnues:
            problemes.append(f"plateformes inconnues : {inconnues}")
    return problemes


@dataclass(frozen=True)
class FicheOutil:
    """Ligne du catalogue, pour ``estran outils lister`` et l'interface."""

    nom: str
    description: str
    categories: tuple[str, ...]
    plateformes: tuple[str, ...]
    origine: str
    disponible: bool
    raison: str = ""


class CatalogueOutils:
    """Outils déclarés (EF-OUT-01), filtrés par plateforme.

    Un outil dont la fiche est incomplète est refusé ; un nom déjà pris aussi (le premier
    inscrit garde le nom : outils intégrés, puis plugins, puis MCP).
    """

    def __init__(self, plateforme: str) -> None:
        self.plateforme = plateforme
        self._outils: dict[str, tuple[Outil, dict[str, Any], str]] = {}
        self._refus: list[FicheOutil] = []

    def ajouter(self, outil: Outil, origine: str = "estran") -> bool:
        """Inscrit l'outil ; ``False`` s'il est refusé (la raison va dans :meth:`fiches`)."""
        try:
            description = dict(outil.decrire())
        except Exception as exc:
            self.refuser(type(outil).__name__, origine, f"decrire() a échoué : {exc}")
            return False
        nom = str(description.get("nom", type(outil).__name__))
        problemes = valider_description(description)
        if problemes:
            self.refuser(nom, origine, "; ".join(problemes), description)
            return False
        if nom in self._outils:
            self.refuser(nom, origine, f"nom déjà pris par {self._outils[nom][2]}", description)
            return False
        self._outils[nom] = (outil, description, origine)
        return True

    def refuser(
        self, nom: str, origine: str, raison: str, description: Mapping[str, Any] | None = None
    ) -> None:
        d = description or {}
        self._refus.append(
            FicheOutil(
                nom=nom,
                description=str(d.get("description", "")),
                categories=tuple(str(c) for c in d.get("categories") or ()),
                plateformes=tuple(str(p) for p in d.get("plateformes") or ()),
                origine=origine,
                disponible=False,
                raison=raison,
            )
        )

    def _compatible(self, description: Mapping[str, Any]) -> bool:
        plateformes = description["plateformes"]
        return "*" in plateformes or self.plateforme in plateformes

    def outils(self) -> list[Outil]:
        """Outils utilisables sur cette plateforme, triés par nom."""
        return [
            outil
            for nom, (outil, description, _) in sorted(self._outils.items())
            if self._compatible(description)
        ]

    def outil(self, nom: str) -> Outil | None:
        trouve = self._outils.get(nom)
        return trouve[0] if trouve is not None else None

    def fiches(self) -> list[FicheOutil]:
        fiches = [
            FicheOutil(
                nom=nom,
                description=str(d["description"]),
                categories=tuple(str(c) for c in d["categories"]),
                plateformes=tuple(str(p) for p in d["plateformes"]),
                origine=origine,
                disponible=self._compatible(d),
                raison="" if self._compatible(d) else f"non pris en charge sur {self.plateforme}",
            )
            for nom, (_, d, origine) in sorted(self._outils.items())
        ]
        return fiches + self._refus


# --- Chemins ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Racine:
    """Dossier visible des outils : nom (montage), chemin réel, droit d'écriture."""

    nom: str
    chemin: Path
    ecriture: bool


class EspaceFichiers:
    """Dossiers qu'un agent voit pour un projet : son dossier de travail et les autorisés.

    Un chemin relatif part du dossier de travail ; ``<nom>/…`` ou ``/dossiers/<nom>/…``
    désigne un dossier autorisé par son nom de montage (le même que dans le bac à sable) ;
    un chemin absolu doit être dans l'un d'eux. Tout est résolu (``..``, liens
    symboliques) avant d'être comparé aux racines.
    """

    def __init__(self, travail: Path, dossiers: Iterable[DossierAutorise]) -> None:
        self.travail = travail
        racines = [Racine("travail", travail, True)]
        for dossier in dossiers:
            chemin = dossier.chemin.expanduser()
            racines.append(Racine(dossier.nom_montage(), chemin, dossier.ecriture))
        self.racines = racines

    def preparer(self) -> None:
        self.travail.mkdir(parents=True, exist_ok=True)

    def _racine_par_nom(self, nom: str) -> Racine | None:
        return next((r for r in self.racines if r.nom == nom), None)

    def resoudre(self, chemin: str, *, ecriture: bool = False) -> Path:
        """Chemin réel autorisé ; lève :class:`ErreurPermanente` sinon."""
        if not chemin or "\x00" in chemin:
            raise ErreurPermanente("Chemin vide ou invalide.")
        brut = chemin.replace("\\", "/")
        candidat: Path
        parties = [p for p in brut.split("/") if p]
        if brut.startswith("/travail") and (len(parties) == 1 or brut.startswith("/travail/")):
            candidat = self.travail.joinpath(*parties[1:])
        elif brut.startswith("/dossiers/") and len(parties) >= 2:
            racine = self._racine_par_nom(parties[1])
            if racine is None or racine.nom == "travail":
                raise ErreurPermanente(f"Dossier inconnu : « {parties[1]} ».")
            candidat = racine.chemin.joinpath(*parties[2:])
        elif brut.startswith("/") or Path(chemin).is_absolute() or re.match(r"^[A-Za-z]:/", brut):
            candidat = Path(chemin)
        elif parties and (r := self._racine_par_nom(parties[0])) is not None and r.nom != "travail":
            candidat = r.chemin.joinpath(*parties[1:])
        else:
            candidat = self.travail.joinpath(*parties)
        reel = candidat.expanduser().resolve()
        for racine in self.racines:
            base = racine.chemin.resolve()
            if reel == base or reel.is_relative_to(base):
                if ecriture and not racine.ecriture:
                    raise ErreurPermanente(
                        f"« {chemin} » est dans un dossier en lecture seule ({racine.nom})."
                    )
                return reel
        raise ErreurPermanente(
            f"« {chemin} » est hors des dossiers autorisés : "
            + ", ".join(
                f"{r.nom} ({'écriture' if r.ecriture else 'lecture'})" for r in self.racines
            )
            + "."
        )

    def afficher(self, chemin: Path) -> str:
        """Chemin tel que le modèle doit le réutiliser (relatif à sa racine)."""
        reel = chemin.resolve()
        for racine in self.racines:
            base = racine.chemin.resolve()
            if reel == base or reel.is_relative_to(base):
                relatif = reel.relative_to(base).as_posix()
                if racine.nom == "travail":
                    return relatif or "."
                return f"{racine.nom}/{relatif}" if relatif != "." else racine.nom
        return reel.as_posix()


# --- Données externes -------------------------------------------------------------------------

_BALISE = re.compile(r"<(/?)donnees", re.IGNORECASE)


def baliser(source: str, contenu: str, **attributs: str) -> str:
    """Contenu externe dans une balise de données (ET-SEC-04).

    Le contenu ne peut ni fermer la balise ni en ouvrir une autre : seules les balises
    ``donnees`` sont neutralisées, le reste (code, HTML) reste lisible.
    """
    attrs = " ".join(
        f'{cle}="{_echapper_attribut(valeur)}"'
        for cle, valeur in {"source": source, **attributs}.items()
    )
    propre = _BALISE.sub(lambda m: f"&lt;{m.group(1)}donnees", contenu)
    return f"<donnees {attrs}>\n{propre}\n</donnees>"


def _echapper_attribut(valeur: str) -> str:
    return valeur.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def categories_valeurs(categories: Sequence[CategorieAction]) -> list[str]:
    return [c.value for c in categories]
