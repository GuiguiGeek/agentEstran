// Accès depuis le téléphone (ADR 0097) : assistant en étapes sur un « tailscale » simulé par le
// serveur de démonstration (sans mot de passe : la publication reste refusée), au clavier et
// sans violation axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const REGLES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

test("ADR 0097 connecter la machine au tailnet, publication refusée sans mot de passe", async ({ page }) => {
  await page.goto("/#/parametres");
  await page.locator("#contenu").getByRole("link", { name: "Accès depuis le téléphone" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Accès depuis le téléphone" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: /Installer Tailscale\s+Fait/ })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: /Connecter cette machine au tailnet\s+À faire/ })).toBeVisible();

  // Le lien de connexion, en lien et en QR code doublé par le texte.
  await page.getByRole("button", { name: "Obtenir le lien de connexion" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "Lien de connexion obtenu" })).toBeVisible();

  // La démonstration valide aussitôt : la machine apparaît connectée, avec HTTPS.
  await expect(page.getByRole("heading", { level: 2, name: /Connecter cette machine au tailnet\s+Fait/ })).toBeVisible();
  await expect(page.getByText("estran-demo.marees.ts.net").first()).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: /Activer les certificats HTTPS\s+Fait/ })).toBeVisible();

  // Sans mot de passe, pas de publication : la raison est dite, le bouton est inactif.
  await expect(page.getByRole("heading", { level: 2, name: /Protéger l'interface\s+À faire/ })).toBeVisible();
  await expect(page.getByText("L'authentification est désactivée")).toBeVisible();
  await expect(page.getByRole("button", { name: "Publier l'interface dans le tailnet" })).toBeDisabled();
  await expect(page.getByText("tailscale funnel", { exact: false }).first()).toBeVisible();

  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
});

test("ADR 0097 application installable : manifeste, icônes et service worker", async ({ request }) => {
  const manifeste = await request.get("/manifest.webmanifest");
  expect(manifeste.status()).toBe(200);
  expect(manifeste.headers()["content-type"]).toContain("application/manifest+json");
  const contenu = (await manifeste.json()) as { icons: { src: string }[]; display: string };
  expect(contenu.display).toBe("standalone");
  for (const icone of contenu.icons) expect((await request.get(icone.src)).status()).toBe(200);
  expect((await request.get("/sw.js")).headers()["content-type"]).toContain("javascript");
  expect((await request.get("/hors-ligne.html")).status()).toBe(200);
});
