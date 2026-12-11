"""Registre de modèles et affectation des rôles (EF-MOD-03, EF-MOD-04, EF-ROUT-04).

- ``modeles.yaml`` décrit chaque modèle par ses paramètres connus (spécifications techniques,
  section 12.2) : ajouter un modèle revient à ajouter une entrée, sans code.
- ``roles.yaml`` affecte à chaque niveau une liste ordonnée de modèles (le premier disponible
  est utilisé, les suivants servent de repli) et à chaque rôle un modèle, avec des surcharges
  possibles par agent.

Les deux fichiers sont relus à chaud : ``charger_config_modeles`` renvoie un objet immuable
entièrement validé, que l'appelant substitue à l'ancien au début de la boucle suivante
(EF-MOD-07, ET-CFG-02). Aucun nom de modèle n'est codé en dur ailleurs.
"""

from __future__ import annotations

import math
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from estran.core.yaml_source import SourceYaml, lire_yaml, valider
from estran.interfaces.erreurs import ErreurConfiguration


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fournisseur(StrEnum):
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    OPENAI = "openai"
    COMPATIBLE_OPENAI = "compatible-openai"  # Ollama, vLLM, LM Studio… sur le réseau


class ProfilConsignes(StrEnum):
    """Façon de guider le modèle (ADR 0075).

    - ``guide`` : consignes pas à pas, vérifications et limites larges (tours, délai) ; pour
      un modèle local, dont le temps et les tokens ne coûtent presque rien ;
    - ``standard`` : consignes communes et une relecture avant de livrer ;
    - ``autonome`` : consignes communes seules, pour un modèle qui s'organise bien seul.
    """

    GUIDE = "guide"
    STANDARD = "standard"
    AUTONOME = "autonome"


#: Délai d'appel d'un modèle guidé quand l'entrée n'en donne pas (modèle local lent).
DELAI_GUIDE_S = 600.0


class Capacite(StrEnum):
    OUTILS = "outils"
    THINKING = "thinking"
    VISION = "vision"
    SORTIE_STRUCTUREE = "sortie_structuree"
    CACHE_PROMPT = "cache_prompt"


class Role(StrEnum):
    """Rôles de modèle hors exécution (EF-MOD-04) ; l'exécution passe par les niveaux."""

    CLASSEMENT = "classement"
    CURATEUR = "curateur"
    COMPACTION = "compaction"
    ETIQUETAGE = "etiquetage"
    VALIDATION = "validation"
    RESUME_FORUM = "resume_forum"
    #: Contrôleur d'approbation indépendant (EF-HUM-03, ET-SEC-05) ; facultatif dans
    #: roles.yaml : à défaut, le modèle du rôle « validation ».
    CONTROLE = "controle"
    #: Répartiteur des demandes du propriétaire (ADR 0059) ; facultatif dans roles.yaml :
    #: à défaut, le modèle du rôle « classement ».
    REPARTITION = "repartition"


#: Tokenizers spéciaux ; toute autre valeur est le nom d'un tokenizer local.
TOKENIZER_API = "api"
TOKENIZER_ESTIMATION = "estimation"

NomModele = Annotated[
    str,
    Field(
        pattern=r"^[a-z0-9][a-z0-9._-]*$",
        max_length=64,
        description="Nom local libre : minuscules, chiffres, point, tiret, souligné.",
    ),
]


class Prix(_Strict):
    """Prix en dollars par million de tokens (0 pour un modèle local)."""

    entree: float = Field(ge=0)
    sortie: float = Field(ge=0)
    cache_lu: float | None = Field(
        default=None, ge=0, description="Absent : prix d'entrée (estimation prudente)."
    )
    cache_ecrit: float | None = Field(
        default=None, ge=0, description="Absent : prix d'entrée (estimation prudente)."
    )

    def cout(
        self,
        tokens_entree: int,
        tokens_sortie: int,
        tokens_cache_lu: int = 0,
        tokens_cache_ecrit: int = 0,
    ) -> float:
        """Coût d'un appel (EF-BUD-02). ``tokens_entree`` exclut les tokens de cache."""
        lu = self.entree if self.cache_lu is None else self.cache_lu
        ecrit = self.entree if self.cache_ecrit is None else self.cache_ecrit
        total = (
            tokens_entree * self.entree
            + tokens_sortie * self.sortie
            + tokens_cache_lu * lu
            + tokens_cache_ecrit * ecrit
        )
        return total / 1_000_000


class Parametres(_Strict):
    """Paramètres d'appel par défaut d'un modèle."""

    temperature: float | None = Field(default=None, ge=0, le=2)
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = Field(
        default=None, description="Effort de raisonnement, pour les modèles qui l'acceptent."
    )
    budget_thinking: int | None = Field(
        default=None, ge=1024, description="Budget de thinking fixe (anciens modèles seulement)."
    )
    delai_s: float = Field(default=120, gt=0, description="Délai maximal d'un appel, secondes.")
    reessais: int = Field(
        default=3, ge=1, le=10, description="Essais sur erreur temporaire avant repli (ET-BCL-02)."
    )
    supplementaires: dict[str, Any] = Field(
        default_factory=dict, description="Paramètres transmis tels quels au fournisseur."
    )


class Limites(_Strict):
    requetes_par_minute: int | None = Field(default=None, ge=1)
    tokens_par_minute: int | None = Field(default=None, ge=1)


class EntreeModele(_Strict):
    """Une entrée du registre (spécifications techniques, section 12.2)."""

    nom: NomModele
    fournisseur: Fournisseur
    identifiant: str = Field(min_length=1, description="Identifiant chez le fournisseur.")
    point_acces: str | None = Field(
        default=None, description="URL ; obligatoire pour un serveur compatible OpenAI."
    )
    secret: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_]+$",
        description="Nom du secret dans le Coffre (jamais la valeur).",
    )
    fenetre: int = Field(gt=0, description="Fenêtre de contexte, en tokens.")
    sortie_max: int = Field(gt=0, description="Sortie maximale, en tokens.")
    prix: Prix
    capacites: frozenset[Capacite] = frozenset()
    tokenizer: str = Field(
        min_length=1, description="« api », « estimation » ou nom d'un tokenizer local."
    )
    parametres: Parametres = Field(default_factory=Parametres)
    repli: NomModele | None = Field(default=None, description="Modèle du registre en repli.")
    limites: Limites = Field(default_factory=Limites)
    profil: ProfilConsignes | None = Field(
        default=None,
        description=(
            "Façon de guider le modèle : guide, standard ou autonome. Absent : guide pour un "
            "modèle compatible OpenAI (local), standard sinon."
        ),
    )
    consignes: str = Field(
        default="", max_length=4000, description="Consignes ajoutées pour ce modèle seulement."
    )

    @field_validator("point_acces")
    @classmethod
    def _url_http(cls, valeur: str | None) -> str | None:
        if valeur is not None and not valeur.startswith(("http://", "https://")):
            raise ValueError("doit commencer par http:// ou https://")
        return valeur

    @model_validator(mode="before")
    @classmethod
    def _delai_guide(cls, donnees: Any) -> Any:
        """Un modèle guidé sans délai d'appel déclaré reçoit un délai long (ADR 0075)."""
        if not isinstance(donnees, dict):
            return donnees
        profil = donnees.get("profil")
        if profil is None:
            guide = str(donnees.get("fournisseur")) == Fournisseur.COMPATIBLE_OPENAI.value
        else:
            guide = str(profil) == ProfilConsignes.GUIDE.value
        parametres = donnees.get("parametres") or {}
        if guide and isinstance(parametres, dict) and "delai_s" not in parametres:
            donnees = {**donnees, "parametres": {**parametres, "delai_s": DELAI_GUIDE_S}}
        return donnees

    @property
    def profil_effectif(self) -> ProfilConsignes:
        if self.profil is not None:
            return self.profil
        if self.fournisseur is Fournisseur.COMPATIBLE_OPENAI:
            return ProfilConsignes.GUIDE
        return ProfilConsignes.STANDARD

    @model_validator(mode="after")
    def _coherence(self) -> Self:
        if self.fournisseur is Fournisseur.COMPATIBLE_OPENAI and not self.point_acces:
            raise ValueError(
                "un modèle « compatible-openai » exige point_acces, par exemple "
                "http://serveur-gpu.local:11434/v1 pour Ollama"
            )
        if self.sortie_max > self.fenetre:
            raise ValueError("sortie_max ne peut pas dépasser fenetre")
        if self.repli == self.nom:
            raise ValueError("un modèle ne peut pas être son propre repli")
        return self

    def a_la_capacite(self, capacite: Capacite | str) -> bool:
        return Capacite(capacite) in self.capacites

    def estimer_cout(self, tokens_entree: int, tokens_sortie: int) -> float:
        return self.prix.cout(tokens_entree, tokens_sortie)


class RegistreModeles(_Strict):
    """Contenu de ``modeles.yaml``."""

    modeles: list[EntreeModele] = Field(min_length=1)

    @model_validator(mode="after")
    def _references(self) -> Self:
        noms = [m.nom for m in self.modeles]
        doublons = sorted({n for n in noms if noms.count(n) > 1})
        if doublons:
            raise ValueError(f"noms de modèles en double : {', '.join(doublons)}")
        connus = set(noms)
        for m in self.modeles:
            if m.repli is not None and m.repli not in connus:
                raise ValueError(
                    f"le repli « {m.repli} » du modèle « {m.nom} » n'existe pas dans le registre"
                )
        for m in self.modeles:
            self.chaine_repli(m.nom)  # lève en cas de cycle
        return self

    def noms(self) -> list[str]:
        return [m.nom for m in self.modeles]

    def obtenir(self, nom: str) -> EntreeModele:
        for m in self.modeles:
            if m.nom == nom:
                return m
        raise ErreurConfiguration(f"Modèle inconnu du registre : « {nom} ».")

    def chaine_repli(self, nom: str) -> list[EntreeModele]:
        """Le modèle puis ses replis successifs, dans l'ordre."""
        chaine: list[EntreeModele] = []
        courant: str | None = nom
        while courant is not None:
            if any(m.nom == courant for m in chaine):
                cycle = " → ".join([*(m.nom for m in chaine), courant])
                raise ValueError(f"cycle de replis : {cycle}")
            entree = self.obtenir(courant)
            chaine.append(entree)
            courant = entree.repli
        return chaine


ListeModeles = Annotated[list[NomModele], Field(min_length=1)]


NomNiveau = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=40)]


def modeles_du_niveau(niveaux: dict[str, list[str]], niveau: str) -> list[str]:
    """Liste ordonnée de modèles d'un niveau (EF-ROUT-04) ; erreur si le niveau est inconnu."""
    try:
        return niveaux[str(niveau)]
    except KeyError:
        connus = ", ".join(niveaux)
        raise ErreurConfiguration(
            f"Niveau inconnu de roles.yaml : {niveau!r} (niveaux : {connus})"
        ) from None


class AffectationRoles(_Strict):
    """Un modèle par rôle (EF-MOD-04)."""

    classement: NomModele
    curateur: NomModele
    compaction: NomModele
    etiquetage: NomModele
    validation: NomModele
    resume_forum: NomModele
    controle: NomModele | None = None
    repartition: NomModele | None = None

    def pour(self, role: Role) -> str:
        nom: str | None = getattr(self, role.value)
        if nom is None:  # rôle facultatif : repli sur un rôle voisin
            return self.classement if role is Role.REPARTITION else self.validation
        return nom


class SurchargeAgent(_Strict):
    """Surcharges propres à un agent ; ce qui est absent hérite des valeurs par défaut."""

    niveaux: dict[NomNiveau, ListeModeles] = Field(default_factory=dict)
    roles: dict[Role, NomModele] = Field(default_factory=dict)


class ConfigRoles(_Strict):
    """Contenu de ``roles.yaml``."""

    #: Niveaux du plus léger au plus fort (EF-ROUT-01) : leur nombre et leur nom sont libres,
    #: l'ordre du fichier est celui des escalades. Chacun pointe vers une liste ordonnée de
    #: modèles (EF-ROUT-04).
    niveaux: dict[NomNiveau, ListeModeles] = Field(min_length=1)
    roles: AffectationRoles
    agents: dict[str, SurchargeAgent] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _surcharges_sur_des_niveaux_connus(self) -> Self:
        for agent, surcharge in self.agents.items():
            inconnus = sorted(set(surcharge.niveaux) - set(self.niveaux))
            if inconnus:
                raise ValueError(f"agent {agent} : niveaux inconnus {inconnus}")
        return self

    @property
    def ordre_niveaux(self) -> tuple[str, ...]:
        """Noms des niveaux, du plus léger au plus fort."""
        return tuple(self.niveaux)

    def references(self) -> list[tuple[tuple[str | int, ...], str]]:
        """Toutes les références à des modèles, avec leur emplacement dans le fichier."""
        refs: list[tuple[tuple[str | int, ...], str]] = []
        for niveau, noms in self.niveaux.items():
            for i, nom in enumerate(noms):
                refs.append((("niveaux", niveau, i), nom))
        for role in Role:
            refs.append((("roles", role.value), self.roles.pour(role)))
        for agent, surcharge in self.agents.items():
            for niveau, noms in surcharge.niveaux.items():
                for i, nom in enumerate(noms):
                    refs.append((("agents", agent, "niveaux", niveau, i), nom))
            for role, nom in surcharge.roles.items():
                refs.append((("agents", agent, "roles", role.value), nom))
        return refs


def _sans_doublons(chaine: list[EntreeModele]) -> list[EntreeModele]:
    vus: set[str] = set()
    resultat = []
    for m in chaine:
        if m.nom not in vus:
            vus.add(m.nom)
            resultat.append(m)
    return resultat


class ConfigModeles(_Strict):
    """Registre et affectations, validés ensemble. Objet immuable, substitué à chaud."""

    registre: RegistreModeles
    roles: ConfigRoles

    def modeles_pour_niveau(self, niveau: str, agent: str | None = None) -> list[EntreeModele]:
        """Modèles à essayer pour un niveau, dans l'ordre, replis de chaque modèle compris."""
        noms = modeles_du_niveau(self.roles.niveaux, niveau)
        surcharge = self.roles.agents.get(agent) if agent else None
        if surcharge is not None and niveau in surcharge.niveaux:
            noms = surcharge.niveaux[niveau]
        chaine = [m for nom in noms for m in self.registre.chaine_repli(nom)]
        return _sans_doublons(chaine)

    def modeles_pour_role(self, role: Role, agent: str | None = None) -> list[EntreeModele]:
        """Le modèle affecté au rôle puis ses replis."""
        nom = self.roles.roles.pour(role)
        surcharge = self.roles.agents.get(agent) if agent else None
        if surcharge is not None and role in surcharge.roles:
            nom = surcharge.roles[role]
        return self.registre.chaine_repli(nom)


def estimer_tokens(texte: str) -> int:
    """Estimation prudente sans tokenizer : environ 3 caractères par token en français."""
    return math.ceil(len(texte) / 3)


def charger_registre(fichier: Path) -> tuple[RegistreModeles, SourceYaml]:
    source = lire_yaml(fichier)
    return valider(source, RegistreModeles), source


def charger_config_modeles(fichier_modeles: Path, fichier_roles: Path) -> ConfigModeles:
    """Charge et valide ``modeles.yaml`` et ``roles.yaml`` ensemble.

    Lève ``ErreurConfiguration`` avec fichier, ligne et correction attendue.
    """
    registre, _ = charger_registre(fichier_modeles)
    source_roles = lire_yaml(fichier_roles)
    roles = valider(source_roles, ConfigRoles)

    connus = set(registre.noms())
    erreurs = [
        f"  - {source_roles.position(emplacement)} "
        f"({'.'.join(str(p) for p in emplacement)}) : modèle « {nom} » absent du registre "
        f"{fichier_modeles} ; modèles connus : {', '.join(sorted(connus))}"
        for emplacement, nom in roles.references()
        if nom not in connus
    ]
    if erreurs:
        raise ErreurConfiguration(
            "\n".join([f"Configuration invalide dans {fichier_roles} :", *erreurs])
        )
    return ConfigModeles(registre=registre, roles=roles)


def schema_registre() -> dict[str, Any]:
    """Schéma JSON publié de ``modeles.yaml`` (ET-CFG-01)."""
    return RegistreModeles.model_json_schema()


def schema_roles() -> dict[str, Any]:
    """Schéma JSON publié de ``roles.yaml`` (ET-CFG-01)."""
    return ConfigRoles.model_json_schema()
