"""Dialogue vocal : transcription de la voix par un serveur Whisper local (ADR 0074).

- ``GET /api/voix`` : réglages de la section ``voix`` d'``interface.yaml`` et disponibilité de
  la transcription locale ;
- ``POST /api/voix/transcrire`` : corps ``audio/wav`` (16 kHz mono, préparé par l'interface) →
  ``{texte}``. L'audio est relayé au serveur configuré (whisper.cpp ``/inference`` ou API
  compatible OpenAI ``/v1/audio/transcriptions``) et n'est jamais gardé.

La lecture à voix haute se fait dans l'interface, par les voix du système (``speechSynthesis``).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request

from estran.interfaces.erreurs import ErreurConfiguration

__all__ = ["ajouter_routes_voix"]

journal = logging.getLogger("estran.api.voix")
TAILLE_MAX = 25 * 1024 * 1024
AIDE = (
    "Installez un serveur Whisper local, par exemple whisper.cpp : téléchargez "
    "« whisper-server » et un modèle (ggml-small.bin pour le français), lancez "
    "« whisper-server -m ggml-small.bin --port 8178 », puis indiquez "
    "http://127.0.0.1:8178/inference dans Apparence > Voix."
)


def ajouter_routes_voix(app: FastAPI, contexte: Any) -> None:
    def reglages() -> Any:
        try:
            return contexte.config_interface().voix
        except ErreurConfiguration as exc:
            raise HTTPException(500, str(exc)) from None

    @app.get("/api/voix")
    async def voix() -> dict[str, Any]:
        r = reglages()
        return {**r.model_dump(mode="json"), "transcription": bool(r.transcription_adresse),
                "aide": AIDE}  # fmt: skip

    @app.post("/api/voix/transcrire")
    async def transcrire(request: Request) -> dict[str, Any]:
        r = reglages()
        if not r.transcription_adresse:
            raise HTTPException(409, f"Aucun serveur de transcription configuré. {AIDE}")
        audio = await request.body()
        if not audio:
            raise HTTPException(422, "Aucun son reçu.")
        if len(audio) > TAILLE_MAX:
            raise HTTPException(413, "Enregistrement trop long (25 Mo au plus).")
        champs = {"language": r.langue, "response_format": "json", "temperature": "0"}
        if r.transcription_format == "openai":
            champs["model"] = r.transcription_modele
        fichiers = {"file": ("voix.wav", audio, request.headers.get("content-type", "audio/wav"))}
        try:
            async with httpx.AsyncClient(timeout=180) as client:
                reponse = await client.post(r.transcription_adresse, data=champs, files=fichiers)
        except httpx.HTTPError as exc:
            journal.warning("Transcription impossible : %s", exc)
            raise HTTPException(
                502,
                f"Le serveur de transcription ({r.transcription_adresse}) ne répond pas : {exc}. "
                f"{AIDE}",
            ) from None
        if reponse.status_code >= 400:
            raise HTTPException(
                502, f"Le serveur de transcription a refusé l'audio ({reponse.status_code}) : "
                f"{reponse.text[:300]}"
            )  # fmt: skip
        try:
            texte = str(reponse.json().get("text", ""))
        except ValueError:
            texte = reponse.text
        return {"texte": " ".join(texte.split())}
