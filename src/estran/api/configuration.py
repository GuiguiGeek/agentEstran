"""Configuration modifiable par formulaires (EF-GUI-03, ADR 0049).

Chaque fichier de ``config/`` est décrit par son modèle Pydantic : le schéma JSON du modèle
dessine le formulaire, le modèle valide chaque saisie (erreurs en français, rattachées au
champ), et l'aide contextuelle de chaque champ vient des commentaires : ceux du fichier
YAML au-dessus de la clé, sinon les commentaires ``#:`` du modèle dans le code.

L'enregistrement réécrit le fichier en gardant ses commentaires (``core.yaml_ecriture``),
après en avoir gardé la version précédente dans ``config/.precedent/``. Les fichiers relus
à chaud par le superviseur prennent effet seuls ; ``estran.yaml`` demande un redémarrage.
Aucun secret n'est saisi ici : la configuration ne contient que des noms de secrets du coffre.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args, get_origin

import yaml
from pydantic import BaseModel, ValidationError

from estran.core.yaml_ecriture import Commentaires, ecrire_yaml_commente, relever_commentaires
from estran.core.yaml_source import _en_francais
from estran.interfaces.erreurs import ErreurConfiguration

__all__ = ["FICHIERS", "FichierConfig", "decrire", "enregistrer", "lister", "valider_saisie"]

#: Versions précédentes gardées par fichier dans ``config/.precedent/``.
GARDES = 10


@dataclass(frozen=True)
class FichierConfig:
    nom: str
    titre: str
    description: str
    modele: Callable[[], type[BaseModel]]
    #: Relu à chaud par le superviseur ; sinon, redémarrage nécessaire.
    a_chaud: bool = True
    #: Contrôle de cohérence avec les autres fichiers, après la validation du modèle.
    coherence: Callable[[Path, dict[str, Any]], list[str]] | None = None

    @property
    def fichier(self) -> str:
        return f"{self.nom}.yaml"


def _modele(chemin: str, nom: str) -> Callable[[], type[BaseModel]]:
    def charger() -> type[BaseModel]:
        module = __import__(chemin, fromlist=[nom])
        return getattr(module, nom)  # type: ignore[no-any-return]

    return charger


def _coherence_routage(dossier: Path, donnees: dict[str, Any]) -> list[str]:
    """Niveaux de routage.yaml connus de roles.yaml (EF-ROUT-01)."""
    from estran.core.registre_modeles import ConfigRoles
    from estran.core.routage import ConfigRoutage, verifier_niveaux

    roles = dossier / "roles.yaml"
    if not roles.is_file():
        return []
    try:
        ordre = ConfigRoles.model_validate(yaml.safe_load(roles.read_text("utf-8")) or {})
    except ValidationError:
        return []
    return verifier_niveaux(ConfigRoutage.model_validate(donnees), ordre.ordre_niveaux)


_DESCRIPTIONS = (
    ("agents", "Agents", "Profils des agents, salons du forum, limites du bus et ressources.",
     "estran.core.multi_agents", "ConfigAgents"),
    ("modeles", "Registre de modèles", "Modèles : fournisseur, point d'accès, prix, secret.",
     "estran.core.registre_modeles", "RegistreModeles"),
    ("roles", "Rôles et niveaux", "Modèles par niveau de routage et par rôle.",
     "estran.core.registre_modeles", "ConfigRoles"),
    ("routage", "Routage", "Règles de choix du niveau d'une carte et escalades.",
     "estran.core.routage", "ConfigRoutage"),
    ("budgets", "Budgets", "Plafonds de coût et de tokens : carte, agent, projet, global.",
     "estran.core.budgets", "ConfigBudgets"),
    ("politique", "Règles d'approbation", "Autorisé, approbation ou interdit, par catégorie.",
     "estran.core.politique", "ConfigPolitique"),
    ("outils", "Outils", "Outils activés, serveurs MCP et bac à sable.",
     "estran.core.outils", "ConfigOutils"),
    ("sources", "Sources du RAG", "Dossiers, dépôts, sites et boîtes e-mail indexés.",
     "estran.modules.rag.sources", "FichierSources"),
    ("estran", "Installation et canaux", "Données, interface, canaux Telegram et e-mail.",
     "estran.core.config", "ConfigEstran"),
    ("alertes", "Alertes", "Règles d'alerte, canaux et plages de silence.",
     "estran.core.alertes", "ConfigAlertes"),
    ("planification", "Tâches planifiées", "Tâches récurrentes et déclencheurs.",
     "estran.core.planification", "ConfigPlanification"),
    ("proactif", "Recherche proactive", "Sessions de veille en lecture seule et plafonds.",
     "estran.core.proactif", "ConfigProactif"),
)  # fmt: skip

FICHIERS: dict[str, FichierConfig] = {
    nom: FichierConfig(
        nom,
        titre,
        description,
        _modele(module, classe),
        a_chaud=nom != "estran",
        coherence=_coherence_routage if nom == "routage" else None,
    )
    for nom, titre, description, module, classe in _DESCRIPTIONS
}


# --- Aide contextuelle ---------------------------------------------------------------------

_CHAMP = re.compile(r"^\s+(\w+)\s*:")


def _commentaires_du_code(classe: type) -> dict[str, str]:
    """Commentaires ``#:`` placés au-dessus de chaque champ dans la classe."""
    try:
        lignes = inspect.getsource(classe).splitlines()
    except (OSError, TypeError):
        return {}
    aides: dict[str, str] = {}
    tampon: list[str] = []
    for ligne in lignes[1:]:
        texte = ligne.strip()
        if texte.startswith("#:"):
            tampon.append(texte.removeprefix("#:").strip())
            continue
        champ = _CHAMP.match(ligne)
        if champ and tampon:
            aides[champ.group(1)] = " ".join(tampon)
        tampon = []
    return aides


def _classes(modele: type[BaseModel]) -> dict[str, type[BaseModel]]:
    """Le modèle et tous les modèles imbriqués, par nom de classe."""
    vus: dict[str, type[BaseModel]] = {}

    def visiter(annotation: Any) -> None:
        if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
            if annotation.__name__ in vus:
                return
            vus[annotation.__name__] = annotation
            for champ in annotation.model_fields.values():
                visiter(champ.annotation)
            return
        if get_origin(annotation) is not None or get_args(annotation):
            for argument in get_args(annotation):
                visiter(argument)

    visiter(modele)
    return vus


def _ajouter_aides(schema: dict[str, Any], modele: type[BaseModel]) -> None:
    classes = _classes(modele)
    cibles = [(schema, modele)] + [
        (definition, classes[nom])
        for nom, definition in schema.get("$defs", {}).items()
        if nom in classes
    ]
    for definition, classe in cibles:
        aides = _commentaires_du_code(classe)
        for nom, propriete in definition.get("properties", {}).items():
            if not propriete.get("description") and nom in aides:
                propriete["description"] = aides[nom]


def _aides_du_fichier(
    commentaires: Commentaires, donnees: Any, chemin: tuple[Any, ...] = ()
) -> dict[str, str]:
    """Aide de chaque clé présente, depuis les commentaires du fichier, par chemin « a.b.0.c »."""
    aides: dict[str, str] = {}
    if isinstance(donnees, Mapping):
        for cle, valeur in donnees.items():
            sous = (*chemin, str(cle))
            # L'en-tête du fichier précède la première clé : ce n'est pas son aide.
            texte = "" if sous == ("version_format",) else commentaires.aide(sous)
            if texte:
                aides[".".join(str(x) for x in sous)] = texte
            aides.update(_aides_du_fichier(commentaires, valeur, sous))
    elif isinstance(donnees, list):
        for i, valeur in enumerate(donnees):
            aides.update(_aides_du_fichier(commentaires, valeur, (*chemin, i)))
    return aides


# --- Lecture, validation, écriture ---------------------------------------------------------


def _fichier(nom: str) -> FichierConfig:
    try:
        return FICHIERS[nom]
    except KeyError:
        raise KeyError(nom) from None


def _lire(dossier: Path, f: FichierConfig) -> tuple[str, dict[str, Any]]:
    chemin = dossier / f.fichier
    texte = chemin.read_text(encoding="utf-8") if chemin.is_file() else ""
    try:
        donnees = yaml.safe_load(texte) if texte else {}
    except yaml.YAMLError as exc:
        raise ErreurConfiguration(f"YAML illisible dans {chemin} : {exc}") from exc
    if donnees is None:
        donnees = {}
    if not isinstance(donnees, dict):
        raise ErreurConfiguration(f"{chemin} doit contenir un dictionnaire YAML à la racine.")
    return texte, donnees


def lister(dossier: Path) -> list[dict[str, Any]]:
    return [
        {"nom": f.nom, "titre": f.titre, "description": f.description, "fichier": f.fichier,
         "existe": (dossier / f.fichier).is_file(), "a_chaud": f.a_chaud}
        for f in FICHIERS.values()
    ]  # fmt: skip


def decrire(dossier: Path, nom: str) -> dict[str, Any]:
    """Schéma enrichi de l'aide, valeur actuelle et aide tirée des commentaires du fichier."""
    f = _fichier(nom)
    modele = f.modele()
    schema = modele.model_json_schema(by_alias=True)
    _ajouter_aides(schema, modele)
    texte, donnees = _lire(dossier, f)
    return {
        "nom": f.nom, "titre": f.titre, "description": f.description, "fichier": f.fichier,
        "a_chaud": f.a_chaud, "schema": schema, "valeur": donnees,
        "aides": _aides_du_fichier(relever_commentaires(texte), donnees),
        "erreurs": valider_saisie(dossier, nom, donnees),
    }  # fmt: skip


def valider_saisie(dossier: Path, nom: str, donnees: Any) -> list[dict[str, Any]]:
    """Erreurs de la saisie, chacune avec son chemin (liste de clés) et un message français."""
    f = _fichier(nom)
    if not isinstance(donnees, dict):
        return [{"chemin": [], "message": "la configuration doit être un dictionnaire"}]
    try:
        f.modele().model_validate(donnees)
    except ValidationError as exc:
        return [
            {"chemin": [p for p in e["loc"] if not str(p).startswith("function-")],
             "message": _en_francais(e)}
            for e in exc.errors()
        ]  # fmt: skip
    if f.coherence is not None:
        return [{"chemin": [], "message": m} for m in f.coherence(dossier, donnees)]
    return []


def enregistrer(dossier: Path, nom: str, donnees: Any) -> dict[str, Any]:
    """Valide puis écrit le fichier ; la version précédente part dans ``.precedent/``."""
    erreurs = valider_saisie(dossier, nom, donnees)
    if erreurs:
        return {"enregistre": False, "erreurs": erreurs}
    f = _fichier(nom)
    texte, _ = _lire(dossier, f)
    chemin = dossier / f.fichier
    if texte:
        precedent = dossier / ".precedent"
        precedent.mkdir(exist_ok=True)
        horodatage = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        (precedent / f"{f.nom}-{horodatage}.yaml").write_text(texte, encoding="utf-8")
        for ancien in sorted(precedent.glob(f"{f.nom}-*.yaml"))[:-GARDES]:
            ancien.unlink()
        nouveau = ecrire_yaml_commente(donnees, texte)
    else:
        entete = f"# yaml-language-server: $schema=./schemas/{f.nom}.schema.json\n"
        nouveau = entete + ecrire_yaml_commente(donnees)
    provisoire = chemin.with_name(chemin.name + ".tmp")
    provisoire.write_text(nouveau, encoding="utf-8", newline="\n")
    provisoire.replace(chemin)
    return {"enregistre": True, "erreurs": [], "redemarrage_requis": not f.a_chaud}
