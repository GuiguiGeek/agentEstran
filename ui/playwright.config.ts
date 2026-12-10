import { defineConfig, devices } from "@playwright/test";

// Tests de bout en bout et d'accessibilité (axe-core) de l'interface, ET-ACC-02.
// Le serveur de démonstration sert l'application construite (pnpm build) avec des données
// jetables et un superviseur simulé.
const port = Number(process.env.ESTRAN_E2E_PORT ?? 8799);
const chromium = process.env.ESTRAN_CHROMIUM; // navigateur déjà installé (facultatif)

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    locale: "fr-FR",
    trace: "off",
    ...devices["Desktop Chrome"],
    launchOptions: chromium ? { executablePath: chromium } : {},
  },
  webServer: [
    {
      command: `uv run python e2e/serveur_demo.py --port ${port}`,
      url: `http://127.0.0.1:${port}/api/etat`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "pipe",
    },
    {
      // Même démonstration, mot de passe exigé (EF-TDB-07) : e2e/authentification.spec.ts.
      command: `uv run python e2e/serveur_demo.py --port ${port + 1} --authentification`,
      url: `http://127.0.0.1:${port + 1}/api/session`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "pipe",
    },
    {
      // Installation neuve : assistant de premier lancement (e2e/assistant.spec.ts, ADR 0043).
      command: `uv run python e2e/serveur_demo.py --port ${port + 2} --assistant`,
      url: `http://127.0.0.1:${port + 2}/api/session`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "pipe",
    },
  ],
});
