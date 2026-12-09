"""EF-PLA-01 : serveur local des webhooks signés, et routes de planification de l'API."""

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from estran.api.application import creer_application
from estran.api.donnees import ContexteApi
from estran.core.planification import ConfigPlanification, Planificateur, signature_webhook
from estran.modules.kanban import KanbanSQLite
from estran.modules.planification import RegistrePlanificationSQLite, ServeurWebhooks
from estran.persistance import DossierDonnees, initialiser

DECLENCHEURS = {
    "depot": {"type": "webhook", "secret": "s", "agent": "principal",
              "carte": {"projet": "site", "titre": "Commit {donnees.id}"}},
    "revue": {"type": "cron", "cron": "0 8 * * *", "agent": "principal",
              "carte": {"projet": "veille", "titre": "Revue"}},
}  # fmt: skip


def _planificateur(tmp_path: Path) -> tuple[Planificateur, RegistrePlanificationSQLite, Any]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    registre = RegistrePlanificationSQLite(d.commun_db)
    kanban = KanbanSQLite(d.agent_db("principal"))
    p = Planificateur(
        ConfigPlanification.model_validate({"declencheurs": DECLENCHEURS}), registre,
        lambda _a: kanban, agents=["principal"], lire_secret={"s": "cle"}.get,
    )  # fmt: skip
    return p, registre, (d, kanban)


async def _requete(port: int, brut: bytes) -> tuple[int, dict[str, Any]]:
    lecteur, ecrivain = await asyncio.open_connection("127.0.0.1", port)
    ecrivain.write(brut)
    await ecrivain.drain()
    reponse = await lecteur.read()
    ecrivain.close()
    tete, _, corps = reponse.partition(b"\r\n\r\n")
    return int(tete.split()[1]), json.loads(corps)


def _post(chemin: str, corps: bytes, **entetes: str) -> bytes:
    lignes = [f"POST {chemin} HTTP/1.1", "Host: 127.0.0.1", f"Content-Length: {len(corps)}"]
    lignes += [f"{k.replace('_', '-')}: {v}" for k, v in entetes.items()]
    return ("\r\n".join(lignes) + "\r\n\r\n").encode() + corps


def test_ef_pla_01_serveur_de_webhooks(tmp_path: Path) -> None:
    p, registre, (_d, kanban) = _planificateur(tmp_path)

    async def scenario() -> list[int]:
        serveur = ServeurWebhooks(p.recevoir_webhook, port=0, taille_max=1024)
        await serveur.demarrer()
        corps = b'{"id": "42"}'
        signe = signature_webhook("cle", corps)
        codes = [
            (await _requete(serveur.port, _post("/webhooks/depot", corps,
                                                X_Estran_Signature=signe)))[0],
            (await _requete(serveur.port, _post("/webhooks/depot", corps,
                                                X_Hub_Signature_256="sha256=00")))[0],
            (await _requete(serveur.port, _post("/webhooks/absent", corps)))[0],
            (await _requete(serveur.port, _post("/autre", corps)))[0],
            (await _requete(serveur.port, _post("/webhooks/depot", b"x" * 2000)))[0],
            (await _requete(serveur.port, b"GET /webhooks/depot HTTP/1.1\r\n\r\n"))[0],
        ]  # fmt: skip
        await serveur.fermer()
        await p.tic()
        return codes

    try:
        assert asyncio.run(scenario()) == [202, 401, 404, 404, 413, 405]
        (carte,) = asyncio.run(kanban.lister())
        assert carte.titre == "Commit 42"
    finally:
        registre.fermer()
        kanban.fermer()


def test_api_planification(tmp_path: Path) -> None:
    p, registre, (d, kanban) = _planificateur(tmp_path)
    contexte = ContexteApi(d, tmp_path / "interface.yaml", planification=p)
    client = TestClient(creer_application(contexte), base_url="http://127.0.0.1:8765")
    try:
        reponse = client.get("/api/planification").json()
        assert reponse["disponible"] is True
        noms = [x["nom"] for x in reponse["declencheurs"]]
        assert noms == ["depot", "revue"]
        assert "cout_mois" in reponse["declencheurs"][1]["estimation"]
        assert client.post("/api/planification/revue/declencher", json={}).status_code == 403
        ok = client.post("/api/planification/revue/declencher", json={"a": 1},
                         headers={"X-Estran": "1"})  # fmt: skip
        assert ok.status_code == 202
        absent = client.post("/api/planification/absent/declencher",
                             headers={"X-Estran": "1"})  # fmt: skip
        assert absent.status_code == 404
        seule = ContexteApi(d, tmp_path / "interface.yaml")
        assert TestClient(creer_application(seule), base_url="http://127.0.0.1:8765").get(
            "/api/planification"
        ).json() == {"disponible": False, "declencheurs": []}
        seule.fermer()
    finally:
        contexte.fermer()
        registre.fermer()
        kanban.fermer()
