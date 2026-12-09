import { defineConfig, devices } from "@playwright/test";

// Accessibilité (axe-core, RGAA) et comportement des pages livrées avec l'application de
// bureau : chargement, mises à jour, désinstallation (ET-ACC-06). L'API de Tauri est simulée
// (e2e/simulation.ts) ; les pages sont servies telles quelles.
const port = Number(process.env.ESTRAN_E2E_PORT_BUREAU ?? 8797);
const chromium = process.env.ESTRAN_CHROMIUM;

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    locale: "fr-FR",
    trace: "off",
    ...devices["Desktop Chrome"],
    launchOptions: chromium ? { executablePath: chromium } : {},
  },
  webServer: {
    command: `python3 -m http.server ${port} --bind 127.0.0.1 --directory interface`,
    url: `http://127.0.0.1:${port}/chargement.html`,
    reuseExistingServer: false,
    timeout: 30_000,
    stdout: "ignore",
    stderr: "ignore",
  },
});
