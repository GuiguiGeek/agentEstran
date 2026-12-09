import type { Page } from "@playwright/test";

/** Réponses simulées des commandes de l'application, par nom de commande. */
export type Reponses = Record<string, unknown>;

/**
 * Installe un faux `window.__TAURI__` avant le chargement de la page. Une réponse
 * `{ erreur: "…" }` fait échouer la commande. `window.emettre(evenement, charge)` simule un
 * événement envoyé par l'application ; `window.appels` garde la trace des commandes.
 */
export async function simulerTauri(page: Page, reponses: Reponses): Promise<void> {
  await page.addInitScript((reponses: Reponses) => {
    const ecouteurs: Record<string, ((e: { payload: unknown }) => void)[]> = {};
    const w = window as unknown as Record<string, unknown>;
    const appels: { commande: string; arguments_: unknown }[] = [];
    w.appels = appels;
    w.emettre = (evenement: string, charge: unknown) => {
      for (const f of ecouteurs[evenement] ?? []) f({ payload: charge });
    };
    w.__TAURI__ = {
      core: {
        invoke: async (commande: string, arguments_: unknown) => {
          appels.push({ commande, arguments_ });
          const r = reponses[commande] as { erreur?: string } | undefined;
          if (r && typeof r === "object" && "erreur" in r) throw r.erreur;
          return r ?? null;
        },
      },
      event: {
        listen: async (evenement: string, f: (e: { payload: unknown }) => void) => {
          (ecouteurs[evenement] ??= []).push(f);
          return () => {};
        },
      },
      dialog: { open: async () => "/home/exemple/Bureau" },
      window: { getCurrentWindow: () => ({ close: () => (w.fermee = true) }) },
    };
  }, reponses);
}
