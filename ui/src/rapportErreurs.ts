// Erreurs JavaScript de l'interface versées au journal d'Estran (ADR 0054) : un écran vide
// laisse ainsi une trace (message, pile, page) dans la page « Débogage », composant
// « estran.interface.client ». Une même erreur n'est envoyée qu'une fois par minute.

const DEJA_VUES = new Map<string, number>();
const INTERVALLE_MS = 60_000;

export function signalerErreur(message: string, pile?: string, source?: string, niveau = "ERROR"): void {
  const cle = `${message}|${source ?? ""}`;
  const maintenant = Date.now();
  if ((DEJA_VUES.get(cle) ?? 0) > maintenant - INTERVALLE_MS) return;
  DEJA_VUES.set(cle, maintenant);
  if (DEJA_VUES.size > 200) DEJA_VUES.clear();
  void fetch("/api/debogage/client", {
    method: "POST",
    keepalive: true,
    headers: { "Content-Type": "application/json", "X-Estran": "1" },
    body: JSON.stringify({
      message: message.slice(0, 4000),
      pile: pile?.slice(0, 20_000),
      page: window.location.hash.slice(0, 500) || "#/",
      source: source?.slice(0, 500),
      niveau,
    }),
  }).catch(() => undefined);
}

export function installerRapportErreurs(): void {
  window.addEventListener("error", (e: ErrorEvent) => {
    const erreur = e.error as Error | undefined;
    signalerErreur(e.message || String(erreur), erreur?.stack, e.filename ? `${e.filename}:${e.lineno}:${e.colno}` : undefined);
  });
  window.addEventListener("unhandledrejection", (e: PromiseRejectionEvent) => {
    const raison = e.reason as unknown;
    const message = raison instanceof Error ? raison.message : String(raison);
    signalerErreur(`Promesse rejetée sans traitement : ${message}`, raison instanceof Error ? raison.stack : undefined);
  });
}
