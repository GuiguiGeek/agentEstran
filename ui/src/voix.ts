// Dialogue vocal (ADR 0074) : lecture à voix haute par les voix du système (speechSynthesis,
// locales et gratuites, y compris dans la fenêtre de bureau WebView2) ; dictée enregistrée au
// micro puis transcrite par un serveur Whisper local, ou, à défaut, par la reconnaissance du
// navigateur quand il en a une.

import { apiVoix } from "./api";
import type { ReglagesVoix } from "./api";

export const REGLAGES_VOIX_DEFAUT: ReglagesVoix = {
  transcription_adresse: null,
  transcription_format: "whisper.cpp",
  transcription_modele: "whisper-1",
  langue: "fr",
  lecture_auto: false,
  vitesse: 1,
  voix: null,
};

let reglagesCourants: ReglagesVoix = REGLAGES_VOIX_DEFAUT;
let chargementReglages: Promise<ReglagesVoix> | null = null;
const abonnesReglages = new Set<(v: ReglagesVoix) => void>();

export function lireReglagesVoixCourants(): ReglagesVoix {
  return reglagesCourants;
}

export function chargerReglagesVoix(): Promise<ReglagesVoix> {
  chargementReglages ??= apiVoix
    .reglages()
    .then((r) => {
      publierReglagesVoix(r);
      return reglagesCourants;
    })
    .catch(() => {
      chargementReglages = null;
      return reglagesCourants;
    });
  return chargementReglages;
}

export function publierReglagesVoix(v: Partial<ReglagesVoix>): void {
  reglagesCourants = { ...REGLAGES_VOIX_DEFAUT, ...v };
  chargementReglages = Promise.resolve(reglagesCourants);
  abonnesReglages.forEach((cb) => cb(reglagesCourants));
}

export function abonnerReglagesVoix(cb: (v: ReglagesVoix) => void): () => void {
  abonnesReglages.add(cb);
  return () => {
    abonnesReglages.delete(cb);
  };
}

// --- Lecture -----------------------------------------------------------------------------

export function syntheseDisponible(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

/** Voix du système pour la langue (les voix se chargent parfois après coup). */
export function voixDisponibles(langue: string): Promise<SpeechSynthesisVoice[]> {
  if (!syntheseDisponible()) return Promise.resolve([]);
  const filtrer = () => window.speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith(langue.toLowerCase()));
  const deja = filtrer();
  if (deja.length) return Promise.resolve(deja);
  return new Promise((resolu) => {
    const fin = window.setTimeout(() => resolu(filtrer()), 1500);
    window.speechSynthesis.addEventListener(
      "voiceschanged",
      () => {
        window.clearTimeout(fin);
        resolu(filtrer());
      },
      { once: true },
    );
  });
}

export async function lire(texte: string, reglages: ReglagesVoix): Promise<void> {
  if (!syntheseDisponible() || !texte.trim()) return;
  window.speechSynthesis.cancel();
  const voix = await voixDisponibles(reglages.langue);
  const enonce = new SpeechSynthesisUtterance(texte);
  enonce.lang = voix[0]?.lang ?? reglages.langue;
  enonce.rate = reglages.vitesse;
  enonce.voice = voix.find((v) => v.name === reglages.voix) ?? voix.find((v) => v.localService) ?? voix[0] ?? null;
  await new Promise<void>((resolu) => {
    enonce.onend = () => resolu();
    enonce.onerror = () => resolu();
    window.speechSynthesis.speak(enonce);
  });
}

export function arreterLecture(): void {
  if (syntheseDisponible()) window.speechSynthesis.cancel();
}

// --- Dictée ------------------------------------------------------------------------------

type Reconnaissance = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  processLocally?: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

function constructeurReconnaissance(): (new () => Reconnaissance) | null {
  const w = window as unknown as Record<string, unknown>;
  return (w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null) as (new () => Reconnaissance) | null;
}

export type ModeDictee = "serveur" | "navigateur" | "aucun";

/** Comment dicter ici : serveur Whisper local configuré, reconnaissance du navigateur, ou rien. */
export function modeDictee(reglages: ReglagesVoix): ModeDictee {
  const micro = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
  if (reglages.transcription_adresse && micro && typeof MediaRecorder !== "undefined") return "serveur";
  return constructeurReconnaissance() ? "navigateur" : "aucun";
}

export type Dictee = { arreter: () => Promise<string> };

/** Commence la dictée ; ``arreter`` rend le texte transcrit. */
export async function commencerDictee(reglages: ReglagesVoix): Promise<Dictee> {
  return modeDictee(reglages) === "serveur" ? dicteeServeur() : dicteeNavigateur(reglages);
}

async function dicteeServeur(): Promise<Dictee> {
  const flux = await navigator.mediaDevices.getUserMedia({ audio: true });
  const morceaux: Blob[] = [];
  let enregistreur: MediaRecorder;
  try {
    enregistreur = new MediaRecorder(flux);
    enregistreur.ondataavailable = (e) => morceaux.push(e.data);
    enregistreur.start();
  } catch (exc) {
    flux.getTracks().forEach((t) => t.stop());
    throw exc;
  }
  return {
    arreter: () =>
      new Promise((resolu, rejete) => {
        enregistreur.onstop = () => {
          flux.getTracks().forEach((t) => t.stop());
          const brut = new Blob(morceaux, { type: enregistreur.mimeType });
          versWav(brut)
            .then((wav) => apiVoix.transcrire(wav))
            .then((r) => resolu(r.texte))
            .catch(rejete);
        };
        enregistreur.stop();
      }),
  };
}

function dicteeNavigateur(reglages: ReglagesVoix): Promise<Dictee> {
  const Constructeur = constructeurReconnaissance();
  if (!Constructeur) return Promise.reject(new Error("Dictée indisponible ici : configurez un serveur Whisper local."));
  const r = new Constructeur();
  r.lang = reglages.langue === "fr" ? "fr-FR" : reglages.langue;
  r.interimResults = false;
  r.continuous = true;
  if ("processLocally" in r) r.processLocally = true;
  let texte = "";
  let erreur: string | null = null;
  let termine = false;
  let fini: (() => void) | null = null;
  const conclure = (resolu: (s: string) => void, rejete: (e: Error) => void) =>
    erreur && erreur !== "no-speech"
      ? rejete(new Error(`Reconnaissance vocale du navigateur en échec (${erreur}) : configurez un serveur Whisper local.`))
      : resolu(texte.trim());
  r.onresult = (e) => {
    texte = Array.from(e.results)
      .map((res) => res[0]?.transcript ?? "")
      .join(" ");
  };
  r.onerror = (e) => {
    erreur = e.error;
  };
  r.onend = () => {
    termine = true;
    fini?.();
  };
  r.start();
  return Promise.resolve({
    arreter: () =>
      new Promise((resolu, rejete) => {
        if (termine) {
          conclure(resolu, rejete);
          return;
        }
        fini = () => conclure(resolu, rejete);
        try {
          r.stop();
        } catch {
          termine = true;
          conclure(resolu, rejete);
        }
      }),
  });
}

/** Son enregistré (webm, ogg…) → WAV 16 kHz mono 16 bits, le format attendu par Whisper. */
export async function versWav(brut: Blob): Promise<Blob> {
  const contexte = new AudioContext();
  try {
    const decode = await contexte.decodeAudioData(await brut.arrayBuffer());
    const taux = 16000;
    const hors = new OfflineAudioContext(1, Math.max(1, Math.ceil(decode.duration * taux)), taux);
    const source = hors.createBufferSource();
    source.buffer = decode;
    source.connect(hors.destination);
    source.start();
    return encoderWav((await hors.startRendering()).getChannelData(0), taux);
  } finally {
    void contexte.close();
  }
}

export function encoderWav(echantillons: Float32Array, taux: number): Blob {
  const tampon = new ArrayBuffer(44 + echantillons.length * 2);
  const v = new DataView(tampon);
  const ecrire = (pos: number, texte: string) => [...texte].forEach((c, i) => v.setUint8(pos + i, c.charCodeAt(0)));
  ecrire(0, "RIFF");
  v.setUint32(4, 36 + echantillons.length * 2, true);
  ecrire(8, "WAVE");
  ecrire(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, 1, true);
  v.setUint32(24, taux, true);
  v.setUint32(28, taux * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  ecrire(36, "data");
  v.setUint32(40, echantillons.length * 2, true);
  echantillons.forEach((x, i) => v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x)) * 0x7fff, true));
  return new Blob([tampon], { type: "audio/wav" });
}
