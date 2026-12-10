// Cérémonies WebAuthn côté navigateur (ET-SEC-07, ADR 0050) : conversion base64url ↔ octets
// autour de navigator.credentials, le serveur faisant toutes les vérifications.

import { api } from "./api";

function versOctets(b64: string): ArrayBuffer {
  const normal = b64.replace(/-/g, "+").replace(/_/g, "/");
  const texte = atob(normal + "=".repeat((4 - (normal.length % 4)) % 4));
  const octets = new Uint8Array(texte.length);
  for (let i = 0; i < texte.length; i++) octets[i] = texte.charCodeAt(i);
  return octets.buffer;
}

function versB64(tampon: ArrayBuffer | null): string | null {
  if (!tampon) return null;
  let texte = "";
  for (const octet of new Uint8Array(tampon)) texte += String.fromCharCode(octet);
  return btoa(texte).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

type Descripteur = { type: "public-key"; id: string };

/** Les clés d'accès demandent un contexte sécurisé nommé : localhost ou HTTPS, pas une IP. */
export function clesPossibles(): { possible: boolean; conseil: string | null } {
  if (typeof window.PublicKeyCredential === "undefined")
    return { possible: false, conseil: "Ce navigateur ne gère pas les clés d'accès." };
  const hote = window.location.hostname;
  if (/^[\d.]+$/.test(hote) || hote.includes(":") || hote.startsWith("[")) {
    const port = window.location.port ? `:${window.location.port}` : "";
    return {
      possible: false,
      conseil: `Les clés d'accès demandent une adresse nommée : ouvrez http://localhost${port}/.`,
    };
  }
  return { possible: true, conseil: null };
}

export async function inscrireCle(nom: string): Promise<void> {
  const o = await api.optionsInscriptionCle();
  const cle = (await navigator.credentials.create({
    publicKey: {
      ...o,
      challenge: versOctets(o.challenge),
      user: { ...o.user, id: versOctets(o.user.id) },
      excludeCredentials: o.excludeCredentials.map((c: Descripteur) => ({ ...c, id: versOctets(c.id) })),
    },
  })) as PublicKeyCredential | null;
  if (!cle) throw new Error("Inscription annulée.");
  const r = cle.response as AuthenticatorAttestationResponse;
  await api.inscrireCle(nom, {
    id: cle.id,
    rawId: versB64(cle.rawId),
    type: cle.type,
    response: { clientDataJSON: versB64(r.clientDataJSON), attestationObject: versB64(r.attestationObject) },
  });
}

export async function connecterAvecCle(): Promise<void> {
  const o = await api.optionsConnexionCle();
  const cle = (await navigator.credentials.get({
    publicKey: {
      ...o,
      challenge: versOctets(o.challenge),
      allowCredentials: o.allowCredentials.map((c: Descripteur) => ({ ...c, id: versOctets(c.id) })),
    },
  })) as PublicKeyCredential | null;
  if (!cle) throw new Error("Connexion annulée.");
  const r = cle.response as AuthenticatorAssertionResponse;
  await api.connecterCle({
    id: cle.id,
    rawId: versB64(cle.rawId),
    type: cle.type,
    response: {
      clientDataJSON: versB64(r.clientDataJSON),
      authenticatorData: versB64(r.authenticatorData),
      signature: versB64(r.signature),
      userHandle: versB64(r.userHandle),
    },
  });
}
