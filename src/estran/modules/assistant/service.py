"""Assistant de premier lancement : état des étapes et actions de chacune (ADR 0043).

L'état vit dans ``<racine>/assistant.json`` (propre à la machine, jamais dans le dépôt
d'état) : pour chaque étape, faite ou passée, et la fin de l'assistant. Une installation qui
avait déjà un mot de passe avant l'assistant (``acces.json`` sans ``assistant.json``) est
considérée comme configurée : on ne lui impose rien.

Ce que chaque étape écrit :

- accueil : langue dans ``estran.yaml`` (les réglages d'adaptation passent par
  ``PUT /api/interface``, déjà existant) ;
- compte : mot de passe par ``/api/session/configurer`` (ADR 0038) ; seule étape
  impossible à passer ;
- machine : ``profil_materiel`` dans ``estran.yaml`` ;
- modèles : clés dans le coffre (ADR 0041), adresse du serveur local dans ``modeles.yaml``,
  modèles locaux proposés selon la machine et ajoutés au registre (ADR 0055), puis
  affectations de ``roles.yaml`` refaites avec les seuls modèles utilisables ;
- agent : créé par ``GestionAgents`` (ADR 0036) ;
- Telegram : jeton dans le coffre, ``canaux.telegram`` dans ``estran.yaml`` ;
- source : ``config/sources.yaml`` (ADR 0042), puis indexation en tâche de fond.

Les fichiers YAML sont modifiés valeur par valeur, commentaires conservés
(:mod:`estran.modules.assistant.yaml_edition`).
"""

from __future__ import annotations

import asyncio
import json
import shutil
import stat
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from estran.core.config import ProfilMateriel, charger_config
from estran.core.registre_modeles import EntreeModele, Fournisseur, charger_registre
from estran.interfaces.erreurs import ErreurConfiguration, ErreurEstran
from estran.modules.assistant import machine as detection
from estran.modules.assistant import modeles_locaux as locaux
from estran.modules.assistant import verifications
from estran.modules.assistant.verifications import Verification
from estran.modules.assistant.yaml_edition import ajouter_element, ecrire_valeurs
from estran.modules.coffre import CoffreCompose, coffre_du_processus

__all__ = ["ETAPES", "Assistant", "EtapeInconnue", "affectations"]

NOM_FICHIER = "assistant.json"
FICHIER_ACCES = "acces.json"


@dataclass(frozen=True)
class Etape:
    id: str
    titre: str
    passable: bool = True


ETAPES: tuple[Etape, ...] = (
    Etape("accueil", "Affichage et langue"),
    Etape("compte", "Compte propriétaire", passable=False),
    Etape("donnees", "Emplacement des données"),
    Etape("depart", "Nouvelle installation ou restauration"),
    Etape("machine", "Machine et profil"),
    Etape("modeles", "Modèles de langage"),
    Etape("agent", "Premier agent"),
    Etape("telegram", "Telegram"),
    Etape("source", "Première source de documents"),
)
IDS = tuple(e.id for e in ETAPES)
STATUTS = ("a_faire", "faite", "passee")
LIBELLES_FOURNISSEURS = {
    Fournisseur.ANTHROPIC: "Anthropic (Claude)",
    Fournisseur.GOOGLE: "Google (Gemini)",
    Fournisseur.OPENAI: "OpenAI",
    Fournisseur.COMPATIBLE_OPENAI: "Serveur de modèles local (Ollama, vLLM, LM Studio)",
}
AIDES_FOURNISSEURS = {
    Fournisseur.ANTHROPIC: "Modèles Claude, les plus capables pour les tâches longues.",
    Fournisseur.GOOGLE: "Modèles Gemini ; un palier gratuit existe chez Google.",
    Fournisseur.OPENAI: "Modèles GPT.",
    Fournisseur.COMPATIBLE_OPENAI: "Gratuit et privé : un serveur Ollama sur cette machine ou "
    "une autre du réseau. Sans carte graphique, un petit modèle tourne sur le processeur.",
}


class EtapeInconnue(KeyError):
    pass


def _maintenant() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def affectations(
    utilisables: list[EntreeModele],
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Niveaux et rôles de ``roles.yaml`` refaits avec les seuls modèles utilisables.

    Léger : du moins cher au plus cher ; expert : l'inverse ; standard : le deuxième plus
    cher d'abord (le plus cher est réservé à l'expert quand il y a le choix). Les rôles
    annexes prennent le modèle léger, la validation le standard, et le contrôleur
    d'approbation un modèle différent de la validation quand il en existe un (ET-SEC-05).
    """
    if not utilisables:
        raise ValueError("aucun modèle utilisable")
    croissant = sorted(utilisables, key=lambda m: (m.prix.entree, m.prix.sortie, m.nom))
    decroissant = list(reversed(croissant))
    standard = (
        decroissant[1:2] + decroissant[:1] + decroissant[2:]
        if len(decroissant) > 1
        else decroissant
    )
    niveaux = {
        "leger": [m.nom for m in croissant[:3]],
        "standard": [m.nom for m in standard[:3]],
        "expert": [m.nom for m in decroissant[:3]],
    }
    leger = niveaux["leger"][0]
    validation = niveaux["standard"][0]
    controle = next((m.nom for m in croissant if m.nom != validation), validation)
    roles = {
        "classement": leger,
        "curateur": leger,
        "compaction": leger,
        "etiquetage": leger,
        "validation": validation,
        "resume_forum": leger,
        "controle": controle,
        "repartition": leger,
    }
    return niveaux, roles


class Assistant:
    """État et actions de l'assistant pour une installation."""

    def __init__(
        self,
        racine: Path,
        dossier_config: Path,
        *,
        gestion: Callable[[], Any] | None = None,
        points: Callable[[], Any] | None = None,
        coffre: Callable[[], CoffreCompose] = coffre_du_processus,
        transport: httpx.AsyncBaseTransport | None = None,
        detecteur: Callable[[], detection.Machine] = detection.detecter,
    ) -> None:
        self.racine = racine
        self.dossier_config = dossier_config
        self.chemin = racine / NOM_FICHIER
        self._gestion = gestion
        self._points = points
        self._coffre = coffre
        self.transport = transport
        self._detecteur = detecteur
        self._verrou = threading.Lock()
        self._indexation: dict[str, Any] = {"etat": "aucune"}
        self._fil_indexation: threading.Thread | None = None
        self._restauration: dict[str, Any] | None = None
        #: Téléchargements de modèles locaux en cours ou finis, par identifiant Ollama.
        self._telechargements: dict[str, dict[str, Any]] = {}
        self._taches: set[asyncio.Task[None]] = set()

    # --- fichiers ----------------------------------------------------------------------------

    @property
    def fichier_estran(self) -> Path:
        return self.dossier_config / "estran.yaml"

    @property
    def fichier_modeles(self) -> Path:
        return self.dossier_config / "modeles.yaml"

    @property
    def fichier_roles(self) -> Path:
        return self.dossier_config / "roles.yaml"

    def _lire(self) -> dict[str, Any]:
        try:
            donnees = json.loads(self.chemin.read_text(encoding="utf-8"))
        except FileNotFoundError:
            if (self.racine / FICHIER_ACCES).is_file():
                # Installation antérieure à l'assistant : déjà configurée.
                return {"version": 1, "etapes": {}, "termine": True, "anterieure": True}
            return {"version": 1, "etapes": {}, "termine": False}
        except (OSError, ValueError):
            return {"version": 1, "etapes": {}, "termine": False}
        return donnees if isinstance(donnees, dict) else {"version": 1, "etapes": {}}

    def _ecrire(self, donnees: dict[str, Any]) -> None:
        self.racine.mkdir(parents=True, exist_ok=True)
        provisoire = self.chemin.with_name(self.chemin.name + ".tmp")
        provisoire.write_text(
            json.dumps(donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        provisoire.replace(self.chemin)

    def _modifier(self, action: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        with self._verrou:
            donnees = self._lire()
            donnees.pop("anterieure", None)
            donnees.setdefault("etapes", {})
            action(donnees)
            self._ecrire(donnees)
            return donnees

    # --- état --------------------------------------------------------------------------------

    @property
    def termine(self) -> bool:
        return bool(self._lire().get("termine"))

    def etat(self, *, compte_configure: bool | None = None) -> dict[str, Any]:
        donnees = self._lire()
        statuts: dict[str, Any] = donnees.get("etapes", {})
        compte_existant = (self.racine / FICHIER_ACCES).is_file()
        etapes = []
        for etape in ETAPES:
            info = statuts.get(etape.id) or {}
            statut = info.get("statut", "a_faire")
            if etape.id == "compte" and (compte_configure or compte_existant):
                statut = "faite"
            etapes.append(
                {
                    "id": etape.id,
                    "titre": etape.titre,
                    "statut": statut,
                    "passable": etape.passable,
                    "le": info.get("le"),
                }
            )
        courante = next((e["id"] for e in etapes if e["statut"] == "a_faire"), None)
        return {
            "termine": bool(donnees.get("termine")),
            "termine_le": donnees.get("termine_le"),
            "etapes": etapes,
            "courante": courante,
            "passees": [e["id"] for e in etapes if e["statut"] == "passee"],
            "restauree": bool(donnees.get("restauree")),
        }

    def marquer(self, etape: str, statut: str) -> dict[str, Any]:
        if etape not in IDS:
            raise EtapeInconnue(etape)
        if statut not in STATUTS:
            raise ValueError(f"Statut inconnu : {statut}")
        if statut == "passee" and not next(e for e in ETAPES if e.id == etape).passable:
            raise ValueError("Cette étape ne peut pas être passée : le compte protège l'accès.")

        def action(donnees: dict[str, Any]) -> None:
            donnees["etapes"][etape] = {"statut": statut, "le": _maintenant()}

        self._modifier(action)
        return self.etat()

    def terminer(self) -> dict[str, Any]:
        def action(donnees: dict[str, Any]) -> None:
            for etape in ETAPES:
                info = donnees["etapes"].get(etape.id) or {}
                if info.get("statut", "a_faire") == "a_faire" and etape.passable:
                    donnees["etapes"][etape.id] = {"statut": "passee", "le": _maintenant()}
            donnees["termine"] = True
            donnees["termine_le"] = _maintenant()

        self._modifier(action)
        return self.etat()

    def reprendre(self) -> dict[str, Any]:
        """Rouvre l'assistant (les étapes faites le restent)."""
        self._modifier(lambda d: d.update(termine=False))
        return self.etat()

    # --- accueil et machine --------------------------------------------------------------------

    def enregistrer_langue(self, langue: str) -> None:
        if langue != "fr":
            raise ValueError("Seul le français est disponible pour l'instant.")
        ecrire_valeurs(self.fichier_estran, [(("langue",), langue)])

    def machine(self) -> dict[str, Any]:
        trouvee = self._detecteur()
        proposition = detection.proposer(trouvee)
        try:
            actuel = charger_config(self.fichier_estran).profil_materiel.value
        except ErreurConfiguration:
            actuel = ProfilMateriel.AUTO.value
        return {
            "machine": trouvee.en_dict(),
            "proposition": proposition.en_dict(),
            "profil_actuel": actuel,
            "profils": [
                {"id": p.value, "libelle": detection.LIBELLES_PROFILS[p],
                 "agents_conseilles": detection.AGENTS_CONSEILLES[p]}
                for p in (ProfilMateriel.PC, ProfilMateriel.SERVEUR, ProfilMateriel.RASPBERRYPI)
            ],
        }  # fmt: skip

    def enregistrer_profil(self, profil: str) -> None:
        valeur = ProfilMateriel(profil)
        ecrire_valeurs(self.fichier_estran, [(("profil_materiel",), valeur.value)])

    # --- modèles -------------------------------------------------------------------------------

    def _registre(self) -> list[EntreeModele]:
        registre, _ = charger_registre(self.fichier_modeles)
        return list(registre.modeles)

    def _locaux_verifies(self) -> set[str]:
        return set(self._lire().get("serveurs_locaux_verifies", []))

    def utilisables(self) -> list[EntreeModele]:
        """Modèles dont la clé est au coffre, ou dont le serveur local a été vérifié."""
        coffre = self._coffre()
        verifies = self._locaux_verifies()
        resultat = []
        for modele in self._registre():
            if modele.fournisseur is Fournisseur.COMPATIBLE_OPENAI:
                if modele.nom in verifies:
                    resultat.append(modele)
            elif modele.secret and coffre.lire(modele.secret):
                resultat.append(modele)
        return resultat

    def fournisseurs(self) -> dict[str, Any]:
        coffre = self._coffre()
        modeles = self._registre()
        verifies = self._locaux_verifies()
        groupes: dict[str, dict[str, Any]] = {}
        for modele in modeles:
            fournisseur = modele.fournisseur
            groupe = groupes.setdefault(
                fournisseur.value,
                {
                    "id": fournisseur.value,
                    "libelle": LIBELLES_FOURNISSEURS[fournisseur],
                    "aide": AIDES_FOURNISSEURS[fournisseur],
                    "page_cle": verifications.PAGES_CLES.get(fournisseur),
                    "secret": modele.secret,
                    "configure": False,
                    "modeles": [],
                },
            )
            groupe["modeles"].append(
                {
                    "nom": modele.nom,
                    "identifiant": modele.identifiant,
                    "point_acces": modele.point_acces,
                    "gratuit": modele.prix.entree == 0 and modele.prix.sortie == 0,
                }
            )
            if fournisseur is Fournisseur.COMPATIBLE_OPENAI:
                groupe["configure"] = groupe["configure"] or modele.nom in verifies
            elif modele.secret and coffre.lire(modele.secret):
                groupe["configure"] = True
        utilisables = [m.nom for m in self.utilisables()]
        return {
            "fournisseurs": list(groupes.values()),
            "utilisables": utilisables,
            "coffre": coffre.emplacement,
        }

    async def verifier_cle(self, fournisseur: str, cle: str) -> Verification:
        """Vérifie la clé ; acceptée, elle va au coffre sous le nom du registre."""
        quel = Fournisseur(fournisseur)
        secrets = {m.secret for m in self._registre() if m.fournisseur is quel and m.secret}
        if not secrets:
            return Verification(False, "Aucun modèle de ce fournisseur dans modeles.yaml.")
        resultat = await verifications.verifier_cle(quel, cle, transport=self.transport)
        if resultat.ok:
            coffre = self._coffre()
            for secret in sorted(secrets):
                coffre.ecrire(secret, cle.strip())
            resultat.details["coffre"] = coffre.emplacement
        return resultat

    def oublier_cle(self, fournisseur: str) -> None:
        quel = Fournisseur(fournisseur)
        coffre = self._coffre()
        if quel is Fournisseur.COMPATIBLE_OPENAI:
            self._modifier(lambda d: d.update(serveurs_locaux_verifies=[]))
            return
        for modele in self._registre():
            if modele.fournisseur is quel and modele.secret:
                coffre.supprimer(modele.secret)

    async def verifier_local(self, nom: str, point_acces: str, identifiant: str) -> Verification:
        """Vérifie le serveur ; joignable, son adresse et son modèle vont dans modeles.yaml."""
        modele = next((m for m in self._registre() if m.nom == nom), None)
        if modele is None or modele.fournisseur is not Fournisseur.COMPATIBLE_OPENAI:
            return Verification(False, f"Modèle local inconnu dans modeles.yaml : {nom}")
        identifiant = identifiant.strip() or modele.identifiant
        resultat = await verifications.verifier_serveur_local(
            point_acces, identifiant, transport=self.transport
        )
        if resultat.ok:
            ecrire_valeurs(
                self.fichier_modeles,
                [
                    (("modeles", f"nom={nom}", "point_acces"), point_acces.strip().rstrip("/")),
                    (("modeles", f"nom={nom}", "identifiant"), identifiant),
                ],
            )

            def noter(donnees: dict[str, Any]) -> None:
                verifies = set(donnees.get("serveurs_locaux_verifies", []))
                donnees["serveurs_locaux_verifies"] = sorted(verifies | {nom})

            self._modifier(noter)
        return resultat

    # --- modèles locaux proposés (ADR 0055) ---------------------------------------------------

    def _catalogue(self) -> list[locaux.ModeleLocal]:
        return locaux.charger_catalogue(self.dossier_config)

    def _points_locaux(self) -> tuple[tuple[str, str], ...]:
        """Serveurs du registre déjà vérifiés, cherchés en plus des adresses habituelles.

        Les adresses jamais vérifiées (``serveur-gpu.local`` de l'exemple) ne sont pas
        essayées : leur résolution de nom peut bloquer plusieurs secondes.
        """
        verifies = self._locaux_verifies()
        return tuple(
            ("Ollama" if ":11434" in m.point_acces else "Serveur du registre", m.point_acces)
            for m in self._registre()
            if m.fournisseur is Fournisseur.COMPATIBLE_OPENAI
            and m.point_acces
            and m.nom in verifies
        )

    async def modeles_locaux(self) -> dict[str, Any]:
        """Modèles locaux évalués pour cette machine, serveurs trouvés, aide à l'installation."""
        trouvee = await asyncio.to_thread(self._detecteur)
        serveurs = await locaux.detecter_serveurs(
            transport=self.transport, supplementaires=self._points_locaux()
        )
        ollama = next((s for s in serveurs if s.nom == "Ollama"), None)
        installes = set(ollama.modeles) if ollama else set()
        recommandations = locaux.recommander(trouvee, self._catalogue(), installes)
        dans_registre = {m.identifiant for m in self._registre()}
        verifies = self._locaux_verifies()
        modeles = []
        for reco in recommandations:
            donnees = reco.en_dict()
            donnees["dans_registre"] = reco.modele.identifiant in dans_registre
            donnees["utilisable"] = donnees["nom_registre"] in verifies
            donnees["telechargement"] = self._telechargements.get(reco.modele.identifiant)
            modeles.append(donnees)
        return {
            "machine": {
                "ram_go": trouvee.ram_go,
                "memoire_disponible_go": round(locaux.memoire_disponible_go(trouvee), 1),
                "gpus": [g.nom for g in trouvee.gpus],
            },
            "modeles": modeles,
            "serveurs": [s.en_dict() for s in serveurs],
            "point_acces": ollama.point_acces if ollama else locaux.OLLAMA_LOCAL,
            "installation": locaux.aide_installation(trouvee.systeme),
        }

    def _modele_catalogue(self, identifiant: str) -> locaux.ModeleLocal:
        modele = next((m for m in self._catalogue() if m.identifiant == identifiant), None)
        if modele is None:
            raise ValueError(f"Modèle absent du catalogue des modèles locaux : {identifiant}")
        return modele

    async def ajouter_modele_local(self, identifiant: str, point_acces: str) -> Verification:
        """Inscrit le modèle au registre, puis vérifie qu'Ollama le sert (il devient utilisable)."""
        modele = self._modele_catalogue(identifiant)
        point_acces = point_acces.strip().rstrip("/") or locaux.OLLAMA_LOCAL
        if not point_acces.startswith(("http://", "https://")):
            return Verification(
                False,
                "L'adresse doit commencer par http:// ou https://.",
                [f"Ollama sur cette machine : {locaux.OLLAMA_LOCAL}"],
            )
        entree = locaux.entree_registre(modele, point_acces)
        await asyncio.to_thread(ajouter_element, self.fichier_modeles, ("modeles",), entree)
        resultat = await self.verifier_local(entree["nom"], point_acces, identifiant)
        resultat.details["nom"] = entree["nom"]
        if resultat.ok:
            resultat.message = (
                f"{modele.libelle} est inscrit au registre sous le nom « {entree['nom']} » et "
                "répond : il est utilisable."
            )
        return resultat

    def telecharger_modele_local(self, identifiant: str, point_acces: str) -> dict[str, Any]:
        """Lance en tâche de fond le téléchargement par Ollama ; l'avancement se relit ensuite."""
        self._modele_catalogue(identifiant)
        en_cours = self._telechargements.get(identifiant)
        if en_cours and en_cours["etat"] == "en_cours":
            return en_cours
        point_acces = point_acces.strip().rstrip("/") or locaux.OLLAMA_LOCAL
        etat: dict[str, Any] = {
            "etat": "en_cours", "statut": "démarrage", "pourcent": None, "message": None,
        }  # fmt: skip
        self._telechargements[identifiant] = etat

        async def suivre() -> None:
            try:
                async for avance in locaux.telecharger(
                    point_acces, identifiant, transport=self.transport
                ):
                    etat["statut"] = avance["statut"]
                    fait, total = avance["fait"], avance["total"]
                    if isinstance(fait, int) and isinstance(total, int) and total > 0:
                        etat["pourcent"] = round(100 * fait / total)
                etat.update(statut="inscription au registre", pourcent=100)
                verification = await self.ajouter_modele_local(identifiant, point_acces)
                etat.update(
                    etat="fini" if verification.ok else "echec",
                    message=verification.message
                    if verification.ok
                    else f"Téléchargé, mais pas encore utilisable : {verification.message}",
                )
            except (httpx.HTTPError, RuntimeError, ErreurEstran, ValueError) as exc:
                aide = (
                    " Vérifiez qu'Ollama est lancé et joignable à cette adresse."
                    if isinstance(exc, httpx.HTTPError)
                    else ""
                )
                etat.update(etat="echec", message=f"Échec du téléchargement : {exc}.{aide}")

        tache = asyncio.get_running_loop().create_task(suivre())
        self._taches.add(tache)
        tache.add_done_callback(self._taches.discard)
        return etat

    def affecter_modeles(self) -> dict[str, Any]:
        """Refait niveaux et rôles de ``roles.yaml`` avec les modèles utilisables."""
        utilisables = self.utilisables()
        if not utilisables:
            raise ValueError(
                "Aucun modèle utilisable : vérifiez au moins une clé d'API ou un serveur local."
            )
        niveaux, roles = affectations(utilisables)
        changements: list[tuple[tuple[str, ...], Any]] = [
            (("niveaux", niveau), noms) for niveau, noms in niveaux.items()
        ]
        changements += [(("roles", role), nom) for role, nom in roles.items()]
        ecrire_valeurs(self.fichier_roles, changements)
        return {"niveaux": niveaux, "roles": roles}

    # --- agent ---------------------------------------------------------------------------------

    def agents(self) -> list[str]:
        if self._gestion is None:
            return []
        return list(self._gestion().existants())

    def creer_agent(self, nom: str, titre: str, description: str) -> dict[str, Any]:
        if self._gestion is None:
            raise ErreurConfiguration("Gestion des agents indisponible.")
        from estran.core.multi_agents import ProfilAgent

        gestion = self._gestion()
        # Un agent déjà décrit dans agents.yaml (« principal » par défaut) garde ce profil.
        decrit = nom in gestion.config().agents
        profil = (
            None if decrit else ProfilAgent(titre=titre.strip(), description=description.strip())
        )
        cree = gestion.creer(nom, profil)
        return {"nom": nom, "profil": cree.model_dump(mode="json"), "profil_existant": decrit}

    # --- Telegram ------------------------------------------------------------------------------

    def _secret_telegram(self) -> str:
        try:
            return charger_config(self.fichier_estran).canaux.telegram.secret_jeton
        except ErreurConfiguration:
            return "telegram_jeton"

    async def verifier_telegram(self, jeton: str) -> Verification:
        resultat = await verifications.verifier_telegram(jeton, transport=self.transport)
        if resultat.ok:
            self._coffre().ecrire(self._secret_telegram(), jeton.strip())
        return resultat

    async def chercher_telegram(self) -> Verification:
        jeton = self._coffre().lire(self._secret_telegram())
        if not jeton:
            return Verification(False, "Vérifiez d'abord le jeton du bot.")
        return await verifications.chercher_utilisateurs_telegram(jeton, transport=self.transport)

    def activer_telegram(self, utilisateurs: list[int]) -> None:
        if not utilisateurs:
            raise ValueError("Indiquez au moins un identifiant Telegram autorisé.")
        if not self._coffre().lire(self._secret_telegram()):
            raise ValueError("Vérifiez d'abord le jeton du bot.")
        ecrire_valeurs(
            self.fichier_estran,
            [
                (("canaux", "telegram", "actif"), True),
                (("canaux", "telegram", "utilisateurs_autorises"), sorted(set(utilisateurs))),
            ],
        )

    # --- source et indexation ------------------------------------------------------------------

    def verifier_source(self, chemin: str) -> Verification:
        return verifications.verifier_dossier(chemin)

    def ajouter_source(self, agent: str, chemin: str, nom: str | None = None) -> dict[str, Any]:
        from estran.modules.rag.sources import Source, inscrire

        verification = verifications.verifier_dossier(chemin)
        if not verification.ok:
            raise ValueError(verification.message)
        if agent not in self.agents():
            raise ValueError(f"Agent inconnu : {agent}. Créez d'abord l'agent.")
        dossier = Path(chemin.strip()).expanduser()
        nom = (nom or dossier.name or "documents").strip()
        inscrire(self.dossier_config, Source(agent=agent, nom=nom, type="dossier",
                                            cible=str(dossier)))  # fmt: skip
        self.lancer_indexation(agent)
        return {"agent": agent, "nom": nom, "cible": str(dossier)}

    def indexation(self) -> dict[str, Any]:
        return dict(self._indexation)

    def lancer_indexation(self, agent: str | None) -> None:
        """Télécharge le modèle d'embedding s'il manque, puis indexe les sources de l'agent
        (de tous les agents si ``agent`` vaut ``None``)."""
        if self._fil_indexation is not None and self._fil_indexation.is_alive():
            return
        self._indexation = {"etat": "en_cours", "message": "Préparation…", "agent": agent}
        self._fil_indexation = threading.Thread(
            target=self._indexer, args=(agent,), name="estran-assistant-indexation", daemon=True
        )
        self._fil_indexation.start()

    def _indexer(self, agent: str | None) -> None:
        from estran.modules.rag.embedding import (
            E5_SMALL_INT8,
            dossier_modele,
            modele_present,
            telecharger_modele,
        )
        from estran.modules.rag.sources import reconstruire

        def signaler(message: str) -> None:
            self._indexation = {**self._indexation, "message": message}

        try:
            dossier = dossier_modele(self.racine, E5_SMALL_INT8)
            if not modele_present(E5_SMALL_INT8, dossier):
                signaler("Téléchargement du modèle d'embedding (une seule fois)…")

                def progression(fichier: str, recu: int, total: int) -> None:
                    signaler(f"Téléchargement de {fichier} : {recu * 100 // max(total, 1)} %")

                telecharger_modele(E5_SMALL_INT8, dossier, progression=progression)
            bilan = asyncio.run(
                reconstruire(self.racine, self.dossier_config, self.agents(), agent=agent,
                             signaler=signaler)
            )  # fmt: skip
        except (ErreurEstran, OSError) as exc:
            self._indexation = {
                "etat": "erreur",
                "agent": agent,
                "message": f"Indexation impossible : {exc}. Relancez-la plus tard avec "
                "« estran rag reconstruire ».",
            }
            return
        if bilan.erreurs:
            self._indexation = {"etat": "erreur", "agent": agent,
                                "message": " ; ".join(bilan.erreurs)}  # fmt: skip
        else:
            resume = ", ".join(f"{cle} : {etat}" for cle, etat in bilan.sources.items())
            self._indexation = {
                "etat": "terminee",
                "agent": agent,
                "message": f"Indexation terminée ({resume or 'aucune source'}).",
            }

    # --- restauration --------------------------------------------------------------------------

    def _points_service(self) -> Any:
        if self._points is None:
            raise ErreurConfiguration("Points de sauvegarde indisponibles ici.")
        return self._points()

    def recuperer(self, source: str, jeton: str | None, phrase: str | None) -> dict[str, Any]:
        """Amène le dépôt d'état (GitHub, dossier ou archive) puis l'analyse."""
        from estran.persistance.sauvegarde.chiffrement import Chiffreur, ErreurChiffrement
        from estran.persistance.sauvegarde.distant import ErreurDistant, PhraseRequise
        from estran.persistance.sauvegarde.migration_machine import (
            ErreurMigration,
            MigrationMachine,
            recuperer,
        )

        if self.agents():
            raise ValueError(
                "Cette installation a déjà des agents : la restauration depuis l'assistant est "
                "réservée à une machine neuve (voir « estran migration » sinon)."
            )
        points = self._points_service()
        destination: Path = points.chemin_depot
        temporaire = destination.with_name(destination.name + ".tmp-import")

        def _nettoyer_temporaire() -> None:
            if not temporaire.exists():
                return

            def _forcer_ecriture(func: Callable[..., Any], path: str, _exc: BaseException) -> None:
                Path(path).chmod(stat.S_IWRITE)
                func(path)

            shutil.rmtree(temporaire, onexc=_forcer_ecriture)

        _nettoyer_temporaire()
        chiffreur = Chiffreur.depuis_phrase(phrase) if phrase else None
        try:
            bilan = recuperer(source.strip(), temporaire, jeton=jeton or None, chiffreur=chiffreur)
        except PhraseRequise:
            _nettoyer_temporaire()
            return {"phrase_requise": True}
        except (ErreurDistant, ErreurMigration, ErreurChiffrement, ValueError) as exc:
            _nettoyer_temporaire()
            raise ValueError(str(exc)) from exc
        except BaseException:
            _nettoyer_temporaire()
            raise
        if destination.exists():
            if any(destination.iterdir()):
                # Dépôt d'état d'une installation neuve (points créés au démarrage) : mis de côté.
                corbeille = (
                    self.racine / "corbeille" / f"etat-estran-{datetime.now(UTC):%Y%m%d-%H%M%S}"
                )
                corbeille.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(destination), str(corbeille))
            else:
                destination.rmdir()
        temporaire.rename(destination)
        from estran.persistance.sauvegarde.reglages_distant import ReglagesDistant

        coffre = self._coffre()
        reglages = ReglagesDistant.charger(self.racine, _config_depot(self.fichier_estran))
        if chiffreur is not None:
            coffre.ecrire(reglages.secret_cle, chiffreur.cle_texte())
        if jeton:
            coffre.ecrire(reglages.secret_jeton, jeton)
        analyse = MigrationMachine(points, coffre).analyser()
        self._restauration = {"source": source}
        return {
            "phrase_requise": False,
            "bilan": {"references": bilan.references, "objets_lfs": bilan.objets_lfs,
                      "chiffre": bilan.chiffre},
            "analyse": analyse.en_dict(),
        }  # fmt: skip

    def importer(
        self,
        reassociations: dict[str, str],
        secrets: dict[str, str],
        reprendre_verrous: bool,
    ) -> dict[str, Any]:
        from estran.persistance.sauvegarde.migration_machine import (
            ErreurMigration,
            MigrationMachine,
        )

        points = self._points_service()
        try:
            rapport = MigrationMachine(points, self._coffre()).importer(
                reassociations=reassociations,
                secrets=secrets,
                reprendre_verrous_perimes=reprendre_verrous,
            )
        except ErreurMigration as exc:
            raise ValueError(str(exc)) from exc
        agents = list(rapport.analyse.agents)

        def action(donnees: dict[str, Any]) -> None:
            donnees["restauree"] = True
            for etape in ("depart", "machine", "modeles", "agent", "telegram", "source"):
                donnees["etapes"][etape] = {"statut": "faite", "le": _maintenant()}

        self._modifier(action)
        if agents:
            self.lancer_indexation(None)
        return {
            "agents": agents,
            "secrets_enregistres": list(rapport.secrets_enregistres),
            "fichiers_config_modifies": list(rapport.fichiers_config_modifies),
            "projets_modifies": rapport.projets_modifies,
            "verrous_repris": list(rapport.verrous_repris),
            "remarques": list(rapport.remarques),
            "actions_a_verifier": list(rapport.restauration.actions_a_verifier),
        }


def _config_depot(fichier: Path) -> Any:
    from estran.core.config import ConfigDepotEtat

    try:
        return charger_config(fichier).depot_etat
    except ErreurConfiguration:
        return ConfigDepotEtat()
