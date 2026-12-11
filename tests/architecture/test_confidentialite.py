"""EF-QUA-04 : aucune donnée ne quitte la machine, sauf vers les services configurés.

Le code qui peut ouvrir une connexion réseau est recensé ici, module par module, avec le
service qu'il joint. Un nouvel accès réseau fait échouer ce test : il faut le justifier et
l'ajouter à la liste, en vérifiant qu'il ne part que vers un service configuré par le
propriétaire. Les envois facultatifs sont coupés dans la configuration livrée.
"""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

from estran.core.config import ConfigTelemetrie

RACINE = Path(__file__).resolve().parents[2]
SOURCES = RACINE / "src" / "estran"

#: Bibliothèques capables d'envoyer des données hors de la machine.
RESEAU = (
    "httpx", "requests", "aiohttp", "urllib.request", "http.client", "litellm", "smtplib",
    "imaplib", "socket", "websockets", "ftplib", "mcp", "dulwich.client", "huggingface_hub",
)  # fmt: skip

#: Module → services joints. Tous sont configurés par le propriétaire ou locaux.
AUTORISES: dict[str, str] = {
    "api/acces_distant.py": "aucun envoi : nom de la machine pour l'accès depuis le réseau",
    "api/serveur.py": "écoute locale de l'interface (127.0.0.1 par défaut)",
    "api/voix.py": "audio de la dictée relayé au seul serveur Whisper réglé par le propriétaire",
    "modules/assistant/machine.py": "aucun envoi : adresses locales de la machine",
    "modules/assistant/service.py": "essais des fournisseurs et canaux saisis dans l'assistant",
    "modules/assistant/verifications.py": "essais des fournisseurs et canaux saisis",
    "modules/assistant/modeles_locaux.py": "Ollama, LM Studio, llama.cpp sur 127.0.0.1 ou "
    "à l'adresse saisie (détection, téléchargement de modèle)",
    "modules/bac_a_sable/mandataire.py": "mandataire local filtrant le réseau du bac à sable",
    "modules/canaux/email.py": "serveur de courriel configuré (canal de secours)",
    "modules/canaux/telegram.py": "API Telegram, si le canal est configuré",
    "modules/modeles/fournisseur_litellm.py": "fournisseurs de modèles du registre",
    "modules/outils/git.py": "API GitHub d'un dépôt déclaré dans outils.yaml (demande de "
    "fusion), soumise à la politique",
    "modules/outils/mcp.py": "serveurs MCP déclarés dans outils.yaml",
    "modules/outils/web.py": "outils web, soumis à la politique et au bac à sable",
    "modules/planification/github.py": "API GitHub d'un déclencheur « github » déclaré "
    "dans planification.yaml (issues d'auteurs autorisés)",
    "modules/rag/connecteurs_email.py": "serveur IMAP d'une source e-mail déclarée",
    "modules/rag/embedding.py": "téléchargement vérifié du modèle d'embedding, ou serveur "
    "d'embedding du réseau configuré",
    "modules/rag/web.py": "sites déclarés comme sources RAG",
    "modules/telemetrie/otlp.py": "récepteur OTLP, coupé par défaut",
    "persistance/sauvegarde/distant.py": "dépôt distant de l'état, aucun par défaut",
    "persistance/sauvegarde/verrou.py": "aucun envoi : nom de la machine dans le verrou",
}


def _imports_reseau(chemin: Path) -> set[str]:
    trouves: set[str] = set()
    for noeud in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
        noms: list[str] = []
        if isinstance(noeud, ast.Import):
            noms = [a.name for a in noeud.names]
        elif isinstance(noeud, ast.ImportFrom) and noeud.module and noeud.level == 0:
            noms = [noeud.module]
        for nom in noms:
            if any(nom == r or nom.startswith(r + ".") for r in RESEAU):
                trouves.add(nom)
    return trouves


def test_ef_qua_04_acces_reseau_recenses() -> None:
    reseau = {
        chemin.relative_to(SOURCES).as_posix()
        for chemin in SOURCES.rglob("*.py")
        if _imports_reseau(chemin)
    }
    inconnus = reseau - set(AUTORISES)
    assert not inconnus, f"accès réseau non recensés (EF-QUA-04) : {sorted(inconnus)}"


def test_ef_qua_04_envois_facultatifs_coupes_par_defaut() -> None:
    assert ConfigTelemetrie().otlp.actif is False
    livree = yaml.safe_load((RACINE / "config" / "estran.yaml").read_text(encoding="utf-8"))
    assert livree["telemetrie"]["otlp"]["actif"] is False
    assert livree["depot_etat"]["distant"] is None
