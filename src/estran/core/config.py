"""Chargement et validation de la configuration d'installation ``estran.yaml``.

- Fichier YAML validé par un modèle Pydantic (ET-CFG-01) ; une erreur indique le fichier,
  l'emplacement de la valeur fautive et la correction attendue (EF-MOD-06).
- Surcharge par variables d'environnement ``ESTRAN_<CHEMIN>``, les niveaux étant séparés
  par deux soulignés : ``ESTRAN_API__PORT=8800`` (ET-CFG-04).
- Un fichier ``.env`` (jamais versionné) peut fournir ces variables en développement.

Les autres fichiers (modeles.yaml, roles.yaml, routage.yaml…) arriveront avec leurs lots.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, model_validator

from estran.interfaces.erreurs import ErreurConfiguration

PREFIXE_ENV = "ESTRAN_"
SEPARATEUR_ENV = "__"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfilMateriel(StrEnum):
    AUTO = "auto"
    PC = "pc"
    SERVEUR = "serveur"
    RASPBERRYPI = "raspberrypi"


class ConfigApi(Strict):
    """API locale et interface web, servies par le superviseur (étape 1.8)."""

    #: Le superviseur sert l'interface ; ``estran interface`` la sert aussi sans lui.
    actif: bool = True
    #: Interface de bouclage par défaut (ET-SEC-06). Une adresse réseau exige HTTPS et
    #: l'authentification (ET-SEC-07, lot 5) : refusée d'ici là.
    hote: str = "127.0.0.1"
    #: Port préféré ; s'il est occupé, un port libre est pris (ET-PLT-04). 0 = au hasard.
    port: int = Field(default=8765, ge=0, le=65535)
    #: Mot de passe exigé pour l'interface (EF-TDB-07, ADR 0038). Au premier lancement,
    #: l'interface propose de le créer ; ``estran interface --mot-de-passe`` le change.
    authentification: bool = True
    #: Session fermée après ce délai sans activité, et au plus tard après ``session_max_h``.
    session_inactivite_min: int = Field(default=120, ge=5, le=7 * 24 * 60)
    session_max_h: int = Field(default=12, ge=1, le=24 * 30)
    #: Accès depuis le téléphone par Tailscale (ADR 0097) : comptes Tailscale admis
    #: (« nom@exemple.fr »). Vide : tout appareil du tailnet, le mot de passe restant exigé.
    telephone_comptes: list[str] = Field(default_factory=list, max_length=50)


class ConfigTelegram(Strict):
    actif: bool = False
    secret_jeton: str = "telegram_jeton"
    utilisateurs_autorises: list[int] = Field(default_factory=list)


class ConfigEmail(Strict):
    """Canal de secours (EF-HUM-06) : SMTP pour l'envoi, IMAP pour les réponses."""

    actif: bool = False
    secret_mot_de_passe: str = "email_mot_de_passe"
    adresses_autorisees: list[str] = Field(default_factory=list)
    #: Adresse d'Estran (expéditeur) ; identifiant de connexion si ``utilisateur`` est vide.
    adresse: str = ""
    utilisateur: str | None = None
    smtp_hote: str = ""
    smtp_port: int = Field(default=465, ge=1, le=65535)
    #: Faux : TLS direct (port 465) ; vrai : STARTTLS (port 587).
    smtp_starttls: bool = False
    #: Vide : envoi seul, les réponses passent par Telegram ou l'interface.
    imap_hote: str | None = None
    imap_port: int = Field(default=993, ge=1, le=65535)
    intervalle_releve_s: float = Field(default=60.0, ge=10)
    #: Commandes retenues seulement si DKIM ou SPF est validé par le serveur (ET-SEC-08).
    exiger_authentification: bool = True


class ConfigCanaux(Strict):
    telegram: ConfigTelegram = Field(default_factory=ConfigTelegram)
    email: ConfigEmail = Field(default_factory=ConfigEmail)


class ConfigSauvegardes(Strict):
    automatiques: bool = True
    intervalle_minutes: int = Field(default=60, ge=1)


class FrequenceSynchro(StrEnum):
    """Fréquence d'envoi du dépôt d'état vers son distant (EF-VER-07, ADR 0041)."""

    APRES_POINT = "apres_point"
    HORAIRE = "horaire"
    QUOTIDIENNE = "quotidienne"
    MANUELLE = "manuelle"


class ConfigDepotEtat(Strict):
    """Dépôt d'état. ``distant``, ``frequence`` et ``chiffrement`` sont les valeurs initiales :
    une fois le distant relié depuis l'interface, ``<données>/distant.json`` les remplace."""

    chemin: str = "etat-estran"
    distant: str | None = None
    secret_jeton: str = "github_jeton_etat"
    chiffrement: bool = True
    secret_cle_chiffrement: str = "cle_chiffrement_etat"
    frequence: FrequenceSynchro = FrequenceSynchro.QUOTIDIENNE


class ConfigOTLP(Strict):
    """Export vers un outil d'observabilité externe (EF-MON-05, ADR 0039) : OTLP/HTTP en JSON
    (Jaeger, Grafana Tempo, SigNoz, collecteur OpenTelemetry…). Coupé par défaut."""

    actif: bool = False
    #: Adresse du récepteur OTLP/HTTP ; ``/v1/traces`` y est ajouté.
    url: str = "http://127.0.0.1:4318"
    #: Nom du secret (variable d'environnement en majuscules) contenant des en-têtes
    #: ``Nom=valeur`` séparés par des virgules, pour un récepteur authentifié.
    secret_entetes: str | None = None
    nom_service: str = "estran"
    taille_file: int = Field(default=5000, ge=100)
    taille_lot: int = Field(default=512, ge=1)
    intervalle_s: float = Field(default=5.0, gt=0, le=300)
    delai_s: float = Field(default=10.0, gt=0, le=120)


#: Opérations de lecture appelées en boucle par les agents et le superviseur (ADR 0053).
OPERATIONS_DISCRETES = (
    "kanban.lister",
    "kanban.lire",
    "kanban.eligible",
    "registreconsommation.totaux",
    "sessionsproactives.lister",
    "journalboucle.boucles_ouvertes",
)


class ConfigTelemetrie(Strict):
    """Collecte des spans (ET-OBS-02) et rétention (EF-MON-04, ET-OBS-03)."""

    actif: bool = True
    #: Capacité de la file mémoire ; au-delà, les spans sont écartés (jamais de blocage).
    taille_file: int = Field(default=10_000, ge=100)
    #: Remplissage de la file (fraction) à partir duquel on échantillonne.
    seuil_echantillonnage: float = Field(default=0.8, gt=0, le=1)
    #: Au-delà du seuil, on garde un span ordinaire sur N (les erreurs sont toujours gardées).
    taux_echantillonnage: int = Field(default=10, ge=1)
    taille_lot: int = Field(default=500, ge=1)
    intervalle_vidage_s: float = Field(default=1.0, gt=0, le=60)
    retention_spans_jours: int = Field(default=30, ge=1)
    retention_minutes_jours: int = Field(default=30, ge=1)
    retention_jours_jours: int = Field(default=365, ge=1)
    #: Relevés de la machine par le superviseur (EF-VIS-11, ET-OBS-05) ; ``null`` les coupe.
    #: Ils suivent la rétention des spans.
    machine_intervalle_s: float | None = Field(default=10.0, ge=1, le=3600)
    #: Lectures banales et répétées (relève du kanban, totaux de budget…) : tracées seulement
    #: en cas d'erreur ou au-delà de ``seuil_lecture_lente_ms``, pour ne pas noyer le journal.
    #: Liste vide : tout est tracé.
    operations_discretes: list[str] = Field(default_factory=lambda: list(OPERATIONS_DISCRETES))
    seuil_lecture_lente_ms: float = Field(default=250.0, ge=0, le=60_000)
    #: Copie des spans vers un outil externe (EF-MON-05) ; la base locale reste la référence.
    otlp: ConfigOTLP = Field(default_factory=ConfigOTLP)


#: Niveaux de journal, du plus bavard au plus grave. ``TRACE`` (5) s'ajoute à ceux de Python.
NIVEAUX_JOURNAL = ("TRACE", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
#: Alias acceptés dans la configuration et les filtres.
ALIAS_NIVEAUX = {"WARN": "WARNING", "FATAL": "CRITICAL", "ERR": "ERROR", "CRIT": "CRITICAL"}


class NiveauJournal(StrEnum):
    TRACE = "TRACE"
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


def normaliser_niveau(valeur: Any) -> Any:
    """``warn`` donne ``WARNING``, ``fatal`` donne ``CRITICAL`` ; le reste passe en majuscules."""
    if isinstance(valeur, str):
        haut = valeur.strip().upper()
        return ALIAS_NIVEAUX.get(haut, haut)
    return valeur


Niveau = Annotated[NiveauJournal, BeforeValidator(normaliser_niveau)]


class ConfigFichiersJournal(Strict):
    """Un fichier texte tournant par processus dans ``<données>/journaux/``."""

    actif: bool = True
    taille_max_mo: float = Field(default=5.0, gt=0, le=500)
    #: Anciens fichiers gardés (``superviseur.log.1`` …).
    nombre: int = Field(default=5, ge=1, le=50)


class ConfigJournal(Strict):
    """Journaux de débogage (ADR 0054) : niveaux par composant, fichiers et base consultable."""

    #: Niveau de tous les composants sans réglage propre.
    niveau: Niveau = NiveauJournal.INFO
    #: Niveau par composant (nom de journal Python, préfixe compris), ex.
    #: ``estran.superviseur: DEBUG`` ou ``litellm: WARNING``. Prioritaire sur ``niveau``.
    niveaux: dict[str, Niveau] = Field(default_factory=dict)
    #: Copie sur la sortie d'erreur (console, journal du service).
    console: bool = True
    fichiers: ConfigFichiersJournal = Field(default_factory=ConfigFichiersJournal)
    #: Copie dans ``telemetrie.db`` (table ``journal``) pour la page « Débogage ».
    base: bool = True
    retention_jours: int = Field(default=14, ge=1, le=365)
    #: Capacité de la file vers la base ; au-delà, les entrées sont écartées et comptées.
    taille_file: int = Field(default=10_000, ge=100)
    #: Durée par défaut d'un niveau changé depuis l'interface ou la ligne de commande, avant
    #: retour à la configuration (évite un DEBUG oublié qui remplit le disque).
    duree_surcharge_min: int = Field(default=60, ge=1, le=10_080)


class LimitesGuidees(Strict):
    """Limites de la boucle quand le modèle a le profil « guide » (ADR 0075) : un modèle
    local prend son temps ; tours et relances ne coûtent presque rien."""

    tours_max: int = Field(default=80, ge=1)
    relances_livrable_max: int = Field(default=3, ge=0, le=5)


class ConfigBoucle(Strict):
    """Garde-fous de la boucle agentique (spécifications techniques 6.1, ET-BCL-04)."""

    #: Tours au plus par boucle ; au-delà, la boucle passe à la validation.
    tours_max: int = Field(default=30, ge=1)
    #: Coupe-circuit : même appel d'outil (mêmes paramètres) demandé N fois dans une boucle.
    repetitions_identiques_max: int = Field(default=3, ge=2)
    #: Coupe-circuit : M tours d'affilée sans élément nouveau (réponse ou résultat d'outil).
    tours_sans_progres_max: int = Field(default=5, ge=1)
    #: Durée du verrou d'une carte, renouvelé à chaque tour (ET-BUS-07).
    bail_s: int = Field(default=300, ge=10)
    #: Longueur maximale (caractères) d'un résultat d'outil remis au modèle.
    longueur_resultat_max: int = Field(default=20_000, ge=100)
    #: Erreurs d'outil d'affilée qui font relancer la carte au niveau supérieur (EF-ROUT-05).
    erreurs_outils_avant_escalade: int = Field(default=3, ge=1)
    #: Relances quand la réponse finale ne contient pas le livrable (vide, ou simple annonce
    #: de fin après une notification) ; 0 désactive (ADR 0057).
    relances_livrable_max: int = Field(default=1, ge=0, le=3)
    #: Suites demandées au modèle quand sa réponse est coupée par la limite de sortie, au
    #: lieu de tout recommencer ; 0 désactive (ADR 0076).
    continuations_max: int = Field(default=6, ge=0, le=20)
    #: Boucles menées en même temps par un agent, chacune sur sa carte (EF-PLA-05).
    boucles_simultanees: int = Field(default=1, ge=1, le=8)
    #: Limites quand le modèle de la carte a le profil « guide » (ADR 0075).
    profil_guide: LimitesGuidees = Field(default_factory=LimitesGuidees)
    #: Outils présentés par tiroirs (ADR 0091) : le noyau d'emblée, le reste (web, git,
    #: coordination, rag, serveurs MCP) ouvert à la demande par ``ouvrir_tiroir``. ``false``
    #: présente tous les outils permis à chaque tour, comme avant.
    outils_par_tiroirs: bool = True


class ConfigCompaction(Strict):
    """Compaction du contexte de travail (EF-CMP, spécifications techniques 6.3, ADR 0017)."""

    #: Seuil en pourcentage de la fenêtre du modèle actif (EF-CMP-02).
    seuil_pourcentage: float = Field(default=60.0, gt=0, le=95)
    #: Seuil absolu en tokens ; prioritaire sur le pourcentage s'il est donné.
    seuil_tokens: int | None = Field(default=None, ge=1000)
    #: Cible basse, en pourcentage de la fenêtre : une fois le seuil franchi, la compaction
    #: descend d'un coup jusqu'ici, puis l'historique reste identique pendant plusieurs tours
    #: (cache de prompt du fournisseur préservé, ADR 0086). Ramenée au seuil si plus haute ;
    #: avec ``seuil_tokens``, la cible garde le même rapport cible / seuil.
    cible_pourcentage: float = Field(default=45.0, gt=0, le=95)
    #: Fenêtre supposée quand le modèle actif est inconnu.
    fenetre_par_defaut: int = Field(default=128_000, ge=4000)
    #: Micro-compaction : résultats d'outils plus anciens que K tours… (EF-CMP-03)
    age_micro_tours: int = Field(default=3, ge=1)
    #: … et plus longs que L tokens.
    taille_micro_tokens: int = Field(default=400, ge=50)
    #: Longueur de l'extrait gardé à la place d'un résultat archivé.
    extrait_caracteres: int = Field(default=300, ge=0)
    #: Raisonnements (messages de l'assistant) récents gardés tels quels (EF-CMP-05).
    thinkings_conserves: int = Field(default=10, ge=0)
    #: Derniers tours jamais touchés par la compaction par modèle ni la troncature.
    tours_recents: int = Field(default=2, ge=1)
    #: Longueur maximale de chaque message montré au modèle de compaction : il n'a besoin
    #: que de l'essentiel pour décider (ADR 0086).
    element_max_caracteres: int = Field(default=1500, ge=200)


def _etages_preuve() -> list[Literal["projet", "transprojet"]]:
    """Par défaut, seuls les souvenirs attribués au propriétaire sont prouvés (ADR 0095)."""
    return []


class ConfigMemoire(Strict):
    """Mémoire, bible et curateur (lot 2, EF-MEM, EF-BIB, EF-CUR, ADR 0016)."""

    #: Budget de tokens du bloc projet injecté au début de chaque boucle (EF-MEM-02).
    budget_injection_tokens: int = Field(default=2000, ge=0)
    #: Décisions actives de la bible injectées au plus (EF-BIB-07).
    decisions_injectees_max: int = Field(default=10, ge=0)
    #: Décroissance : la priorité d'une entrée inutilisée est divisée par deux à chaque
    #: demi-vie, sans que l'entrée soit supprimée (EF-MEM-06).
    demi_vie_jours: float = Field(default=30.0, gt=0)
    #: Part du budget d'injection que les leçons, qui ne décroissent pas, peuvent occuper au
    #: plus (ADR 0088). 0 : aucune leçon injectée ; 1 : pas de plafond.
    part_lecons_max: float = Field(default=0.4, ge=0, le=1)
    #: Sous ce seuil, une proposition du curateur part en file de validation (EF-CUR-03).
    seuil_confiance: float = Field(default=0.6, ge=0, le=1)
    #: Entrées existantes les plus proches montrées au curateur (doublons, contradictions).
    voisins_curation: int = Field(default=8, ge=0, le=50)
    #: Deltas de curations ratées retentés au début de chaque curation (EF-CUR-06).
    reprises_par_curation: int = Field(default=3, ge=0)
    #: Un souvenir attribué au propriétaire cite toujours ses paroles (ADR 0095). Étages où
    #: *tout* souvenir, même un fait tiré du travail, doit en plus être prouvé, sinon file de
    #: validation. Vide par défaut : l'agent garde son autonomie pour ce qu'il apprend seul.
    preuves_exigees: list[Literal["projet", "transprojet"]] = Field(default_factory=_etages_preuve)
    #: Caractères utiles au moins pour qu'une citation prouve quelque chose (« oui » : non).
    preuve_longueur_min: int = Field(default=6, ge=1, le=200)


class ConfigCompetences(Strict):
    """Compétences (étape 2.6, EF-CMPT, ADR 0030)."""

    #: Budget de tokens des descriptions ajoutées aux consignes de chaque boucle (EF-CMPT-02).
    #: 0 : aucune compétence présentée.
    budget_descriptions_tokens: int = Field(default=1500, ge=0)


class ConfigSuperviseur(Strict):
    """Supervision des processus d'agents (étape 1.6, ET-ARC-02, ET-ARC-03, ET-CFG-02)."""

    #: Période des battements envoyés par chaque agent.
    intervalle_battement_s: float = Field(default=2.0, gt=0, le=5)
    #: Silence au-delà duquel un agent est déclaré bloqué, tué puis relancé. Avec la
    #: vérification à la seconde, un crash est détecté en moins de 10 s (ET-ARC-02).
    battement_max_s: float = Field(default=8.0, gt=0, le=60)
    #: Arrêt propre : délai laissé au tour en cours avant interruption (ET-ARC-03). Reste
    #: sous le délai d'arrêt du service (60 s, étape 1.9).
    delai_arret_s: float = Field(default=30.0, ge=1, le=50)
    #: Redémarrage après crash : délai initial, doublé à chaque crash, plafonné.
    redemarrage_initial_s: float = Field(default=1.0, gt=0)
    redemarrage_max_s: float = Field(default=300.0, gt=0)
    #: Durée de fonctionnement après laquelle le délai de redémarrage revient au minimum.
    stabilite_s: float = Field(default=60.0, gt=0)
    #: Attente entre deux recherches de carte quand il n'y a rien à faire (doublée jusqu'au
    #: maximum, remise au minimum dès qu'une carte est traitée).
    attente_min_s: float = Field(default=2.0, gt=0)
    attente_max_s: float = Field(default=30.0, gt=0)
    #: Période de surveillance des fichiers de configuration rechargés à chaud.
    surveillance_config_s: float = Field(default=2.0, gt=0, le=60)
    #: Passerelle des modèles (ADR 0052) : un seul LiteLLM chargé pour tous les agents de
    #: la machine (environ 260 Mo de moins par agent). ``false`` : chaque agent charge le
    #: sien, comme avant.
    passerelle_modeles: bool = True

    @model_validator(mode="after")
    def _coherence(self) -> Self:
        if self.battement_max_s < 2 * self.intervalle_battement_s:
            raise ValueError(
                "battement_max_s doit valoir au moins deux fois intervalle_battement_s."
            )
        if self.redemarrage_max_s < self.redemarrage_initial_s:
            raise ValueError("redemarrage_max_s doit être supérieur à redemarrage_initial_s.")
        if self.attente_max_s < self.attente_min_s:
            raise ValueError("attente_max_s doit être supérieur à attente_min_s.")
        return self


class ConfigEstran(Strict):
    """Contenu de ``estran.yaml`` : paramètres d'installation, non rechargés à chaud."""

    version_format: int = 1
    dossier_donnees: Path | None = None
    profil_materiel: ProfilMateriel = ProfilMateriel.AUTO
    langue: str = "fr"
    api: ConfigApi = Field(default_factory=ConfigApi)
    canaux: ConfigCanaux = Field(default_factory=ConfigCanaux)
    sauvegardes: ConfigSauvegardes = Field(default_factory=ConfigSauvegardes)
    depot_etat: ConfigDepotEtat = Field(default_factory=ConfigDepotEtat)
    telemetrie: ConfigTelemetrie = Field(default_factory=ConfigTelemetrie)
    journal: ConfigJournal = Field(default_factory=ConfigJournal)
    boucle: ConfigBoucle = Field(default_factory=ConfigBoucle)
    memoire: ConfigMemoire = Field(default_factory=ConfigMemoire)
    compaction: ConfigCompaction = Field(default_factory=ConfigCompaction)
    competences: ConfigCompetences = Field(default_factory=ConfigCompetences)
    superviseur: ConfigSuperviseur = Field(default_factory=ConfigSuperviseur)


def _surcharges_env(env: Mapping[str, str]) -> dict[str, Any]:
    """Transforme ``ESTRAN_API__PORT=8800`` en ``{"api": {"port": "8800"}}``."""
    arbre: dict[str, Any] = {}
    for cle, valeur in env.items():
        if not cle.startswith(PREFIXE_ENV):
            continue
        chemin = [p.lower() for p in cle[len(PREFIXE_ENV) :].split(SEPARATEUR_ENV) if p]
        if not chemin:
            continue
        noeud = arbre
        for partie in chemin[:-1]:
            noeud = noeud.setdefault(partie, {})
            if not isinstance(noeud, dict):
                break
        else:
            noeud[chemin[-1]] = valeur
    return arbre


def _fusionner(base: dict[str, Any], dessus: Mapping[str, Any]) -> dict[str, Any]:
    resultat = dict(base)
    for cle, valeur in dessus.items():
        if isinstance(valeur, Mapping) and isinstance(resultat.get(cle), dict):
            resultat[cle] = _fusionner(resultat[cle], valeur)
        else:
            resultat[cle] = valeur
    return resultat


def _formater_erreurs(fichier: Path, erreur: ValidationError) -> str:
    lignes = [f"Configuration invalide dans {fichier} :"]
    for e in erreur.errors():
        emplacement = ".".join(str(p) for p in e["loc"]) or "(racine)"
        lignes.append(f"  - {emplacement} : {e['msg']}")
    return "\n".join(lignes)


def charger_config(
    fichier: Path,
    env: Mapping[str, str] | None = None,
    fichier_env: Path | None = None,
) -> ConfigEstran:
    """Charge ``estran.yaml``, applique les surcharges d'environnement et valide le tout."""
    if fichier_env is not None and fichier_env.is_file():
        load_dotenv(fichier_env, override=False)
    environnement = os.environ if env is None else env

    donnees: dict[str, Any] = {}
    if fichier.is_file():
        try:
            contenu = yaml.safe_load(fichier.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ErreurConfiguration(f"YAML illisible dans {fichier} : {exc}") from exc
        if contenu is not None and not isinstance(contenu, dict):
            raise ErreurConfiguration(f"{fichier} doit contenir un dictionnaire YAML à la racine.")
        donnees = contenu or {}

    donnees = _fusionner(donnees, _surcharges_env(environnement))
    try:
        return ConfigEstran.model_validate(donnees)
    except ValidationError as exc:
        raise ErreurConfiguration(_formater_erreurs(fichier, exc)) from exc


def schema_json() -> dict[str, Any]:
    """Schéma JSON publié pour l'autocomplétion dans les éditeurs (ET-CFG-01)."""
    return ConfigEstran.model_json_schema()
