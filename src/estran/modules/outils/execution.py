"""Outils d'exécution : commande et code, toujours dans le bac à sable (EF-OUT-03, 05).

Chaque appel prépare un bac (dossier de travail du projet en écriture, dossiers autorisés
montés, réseau coupé sauf liste blanche du projet), exécute, puis le détruit. Sans isolation
forte (mode restreint), la fiche porte ``approbation_requise`` : la politique soumet alors
chaque exécution au propriétaire, quelle que soit la règle de la catégorie.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Any, ClassVar

from estran.core.outils import baliser
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.outils import BacASable
from estran.interfaces.types import CategorieAction
from estran.modules.outils.base import OutilBase, RessourcesOutils

__all__ = ["ExecuterCode", "ExecuterCommande", "formater_execution"]

C = CategorieAction

LANGAGES: dict[str, tuple[str, list[str]]] = {
    "python": (".py", ["python3"]),
    "shell": (".sh", ["sh"]),
    "javascript": (".js", ["node"]),
}


def formater_execution(resultat: dict[str, Any], commande: str) -> str:
    """Résultat lisible : code de sortie, puis sorties balisées comme données."""
    etat = f"code de sortie {resultat.get('code')}"
    if resultat.get("delai_depasse"):
        etat = "arrêtée : durée maximale dépassée"
    lignes = [f"Commande {etat} en {resultat.get('duree_s')} s ({resultat.get('mecanisme')})."]
    if resultat.get("tronque"):
        lignes.append("Sortie tronquée à la limite configurée.")
    if resultat.get("disque_depasse"):
        lignes.append("Attention : le dossier de travail dépasse la limite de disque.")
    sortie = str(resultat.get("sortie", ""))
    erreurs = str(resultat.get("erreurs", ""))
    lignes.append(baliser("sortie_standard", sortie or "(vide)", commande=commande[:200]))
    if erreurs:
        lignes.append(baliser("sortie_erreur", erreurs, commande=commande[:200]))
    return "\n".join(lignes)


class _Execution(OutilBase):
    CATEGORIES = (C.EXECUTION,)
    PLATEFORMES = ("*",)

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return ressources.bac is not None

    @property
    def bac(self) -> BacASable:
        assert self.r.bac is not None
        return self.r.bac

    def decrire(self) -> dict[str, Any]:
        fiche = super().decrire()
        if not self.bac.isolation_forte:
            fiche["approbation_requise"] = True
            fiche["consequences"] = (
                "Mode restreint : la commande n'est pas isolée du système (aucun moteur de "
                "conteneurs ni bac à sable du système disponible)."
            )
        if self.bac.mecanisme in ("docker", "podman", "bubblewrap", "wsl"):
            fiche["description"] += (
                " Le dossier de travail est /travail ; les dossiers autorisés sont dans "
                "/dossiers/<nom>. Réseau coupé sauf domaines autorisés pour le projet."
            )
        return fiche

    async def _lancer(
        self, contexte: dict[str, Any], commande: list[str], fichiers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        projet = contexte.get("projet")
        config = self.r.config()
        travail = self.r.dossier_travail(projet)
        travail.mkdir(parents=True, exist_ok=True)
        montages = [
            {"source": str(d.chemin.expanduser()), "nom": d.nom_montage(), "ecriture": d.ecriture}
            for d in config.dossiers_projet(projet)
            if d.chemin.expanduser().is_dir()
        ]
        limites: dict[str, Any] = {
            **config.bac_a_sable.limites.model_dump(),
            "travail": str(travail),
            "montages": montages,
            "reseau": config.reseau_projet(projet),
        }
        id_bac = await self.bac.preparer(limites)
        deposes: list[Path] = []
        try:
            if fichiers:
                dossier_hote = getattr(self.bac, "dossier_hote", None)
                if dossier_hote is None:
                    raise ErreurPermanente("Ce bac à sable ne permet pas d'y déposer un fichier.")
                for relatif, contenu in fichiers.items():
                    cible = dossier_hote(id_bac) / relatif
                    cible.parent.mkdir(parents=True, exist_ok=True)
                    cible.write_text(contenu, encoding="utf-8")
                    deposes.append(cible)
            if self.r.file_cpu is None:
                return await self.bac.executer(id_bac, commande)
            async with self.r.file_cpu():  # CPU partagé entre les agents (EF-AGT-04)
                return await self.bac.executer(id_bac, commande)
        finally:
            for cible in deposes:
                cible.unlink(missing_ok=True)
            await self.bac.detruire(id_bac)


class ExecuterCommande(_Execution):
    NOM = "executer_commande"
    DESCRIPTION = (
        "Exécute une commande shell (sh -c) dans le bac à sable, depuis le dossier de travail "
        "du projet. Durée, mémoire, processus et disque limités."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"commande": {"type": "string", "description": "Ligne de commande."}},
        "required": ["commande"],
    }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        ligne = self.texte(parametres, "commande")
        if self.bac.mecanisme == "restreint" and sys.platform == "win32":
            commande = ["cmd", "/d", "/s", "/c", ligne]
        else:
            commande = ["sh", "-c", ligne]
        return formater_execution(await self._lancer(contexte, commande), ligne)


class ExecuterCode(_Execution):
    NOM = "executer_code"
    DESCRIPTION = (
        "Exécute un programme (python, shell ou javascript) dans le bac à sable, depuis le "
        "dossier de travail du projet. Afficher les résultats avec print."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "code": {"type": "string"},
            "langage": {"type": "string", "enum": sorted(LANGAGES), "default": "python"},
        },
        "required": ["code"],
    }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        code = self.texte(parametres, "code")
        langage = str(parametres.get("langage") or "python")
        if langage not in LANGAGES:
            raise ErreurPermanente(f"Langage non pris en charge : {langage}.")
        extension, interprete = LANGAGES[langage]
        empreinte = hashlib.sha256(code.encode()).hexdigest()[:12]
        relatif = f".estran/code-{empreinte}{extension}"
        resultat = await self._lancer(contexte, [*interprete, relatif], {relatif: code})
        return formater_execution(resultat, f"{langage} ({len(code)} caractères)")
