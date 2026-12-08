"""« Tester ce modèle » : vérification d'une entrée du registre (ET-CFG-05, EF-INS-06).

Vérifie la connexion, le comptage de tokens, la latence et les capacités déclarées qui se
testent par un appel court (outils). Chaque étape donne un résultat immédiat et, en cas
d'échec, un message en français qui dit quoi faire. Le test coûte quelques dizaines de
tokens sur un modèle payant.
"""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field

from estran.core.registre_modeles import Capacite, EntreeModele
from estran.interfaces.erreurs import ErreurEstran
from estran.interfaces.modeles import FournisseurModele
from estran.interfaces.types import MessageModele

Statut = Literal["ok", "echec", "non_verifie"]

MESSAGE_TEST = [MessageModele(role="user", contenu="Réponds uniquement par le mot OK.")]
OUTIL_TEST = {
    "type": "function",
    "function": {
        "name": "donner_meteo",
        "description": "Donne la météo d'une ville.",
        "parameters": {
            "type": "object",
            "properties": {"ville": {"type": "string"}},
            "required": ["ville"],
        },
    },
}
MESSAGE_OUTIL = [
    MessageModele(role="user", contenu="Quel temps fait-il à Brest ? Utilise l'outil donner_meteo.")
]


class Etape(BaseModel):
    nom: str
    statut: Statut
    detail: str
    duree_ms: int | None = None


class RapportTest(BaseModel):
    modele: str
    etapes: list[Etape] = Field(default_factory=list)

    @property
    def reussi(self) -> bool:
        return all(e.statut != "echec" for e in self.etapes)


async def tester_modele(entree: EntreeModele, fournisseur: FournisseurModele) -> RapportTest:
    rapport = RapportTest(modele=entree.nom)
    messages = MESSAGE_TEST

    # 1. Comptage de tokens (local, sans appel payant)
    try:
        nombre = await fournisseur.compter_tokens(messages)
        rapport.etapes.append(
            Etape(
                nom="Comptage de tokens",
                statut="ok",
                detail=f"{nombre} tokens ({entree.tokenizer})",
            )
        )
    except ErreurEstran as exc:
        rapport.etapes.append(Etape(nom="Comptage de tokens", statut="echec", detail=str(exc)))

    # 2. Connexion et latence
    debut = time.perf_counter()
    try:
        reponse = await fournisseur.generer(messages, parametres={"max_tokens": 64})
    except ErreurEstran as exc:
        rapport.etapes.append(Etape(nom="Connexion", statut="echec", detail=str(exc)))
        return rapport  # inutile de tester le reste sans connexion
    duree = int((time.perf_counter() - debut) * 1000)
    texte = reponse.contenu.strip()[:60] or "(réponse vide)"
    rapport.etapes.append(
        Etape(
            nom="Connexion et latence",
            statut="ok",
            detail=f"réponse « {texte} », {reponse.tokens_entree} + {reponse.tokens_sortie} "
            f"tokens, coût {reponse.cout:.6f} $",
            duree_ms=duree,
        )
    )

    # 3. Capacités déclarées
    for capacite in sorted(entree.capacites):
        if capacite is Capacite.OUTILS:
            rapport.etapes.append(await _tester_outils(fournisseur))
        else:
            rapport.etapes.append(
                Etape(
                    nom=f"Capacité « {capacite.value} »",
                    statut="non_verifie",
                    detail="déclarée dans le registre, pas de test automatique pour l'instant",
                )
            )
    return rapport


async def _tester_outils(fournisseur: FournisseurModele) -> Etape:
    nom = "Capacité « outils »"
    debut = time.perf_counter()
    try:
        reponse = await fournisseur.generer(
            MESSAGE_OUTIL, outils=[OUTIL_TEST], parametres={"max_tokens": 256}
        )
    except ErreurEstran as exc:
        return Etape(nom=nom, statut="echec", detail=str(exc))
    duree = int((time.perf_counter() - debut) * 1000)
    if any(a.get("nom") == "donner_meteo" for a in reponse.appels_outils):
        return Etape(nom=nom, statut="ok", detail="appel d'outil reçu", duree_ms=duree)
    return Etape(
        nom=nom,
        statut="echec",
        detail="le modèle n'a pas appelé l'outil : retirez « outils » de ses capacités, "
        "ou vérifiez que le serveur active l'appel d'outils pour ce modèle",
        duree_ms=duree,
    )
