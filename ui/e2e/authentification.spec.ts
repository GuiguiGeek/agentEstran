// EF-TDB-07, ET-SEC-07 (ADR 0038) : premier mot de passe, connexion, déconnexion, au clavier,
// sur le serveur de démonstration lancé avec --authentification (port suivant).

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const port = Number(process.env.ESTRAN_E2E_PORT ?? 8799) + 1;
const base = `http://127.0.0.1:${port}`;
const MOT = "marée basse à Estran";

test("EF-TDB-07 premier mot de passe, déconnexion puis reconnexion", async ({ page, request }) => {
  expect((await request.get(`${base}/api/etat`)).status()).toBe(401);
  await page.goto(`${base}/#/kanban`);
  await expect(page.getByRole("heading", { level: 1, name: "Créer le mot de passe de l'interface" })).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);
  await page.getByLabel("Mot de passe").fill("court");
  await page.getByLabel("Confirmation").fill("court");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toContainText("12 caractères");
  await page.getByLabel("Mot de passe").fill(MOT);
  await page.getByLabel("Confirmation").fill(MOT);
  await page.getByRole("button", { name: "Créer et se connecter" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Travaux en cours" })).toBeVisible();

  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Connexion" })).toBeVisible();
  await page.getByLabel("Mot de passe").fill("pas le bon mot de passe");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toContainText("incorrect");
  await page.getByLabel("Mot de passe").fill(MOT);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Travaux en cours" })).toBeVisible();
  // Le cookie de session n'est pas lisible par les scripts de la page.
  expect(await page.evaluate(() => document.cookie)).toBe("");
});

test("ET-SEC-07 clé d'accès : inscription puis connexion sans mot de passe", async ({ page }) => {
  // Authentificateur virtuel de Chromium : il signe comme une vraie clé (ADR 0050).
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  const local = `http://localhost:${port}`;
  // Adresse IP : la page explique où se rendre.
  await page.goto(`${base}/`);
  await expect(page.getByText(`ouvrez http://localhost:${port}/`)).toBeVisible();

  await page.goto(`${local}/`);
  await page.getByLabel("Mot de passe").fill(MOT);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Accueil" })).toBeVisible();
  await page.goto(`${local}/#/configuration`);
  const section = page.getByRole("region", { name: "Clés d'accès" });
  await expect(section.getByText("Aucune clé inscrite.")).toBeVisible();
  await section.getByLabel("Nom de la clé").fill("Clé virtuelle");
  await section.getByRole("button", { name: "Inscrire une clé d'accès" }).click();
  await expect(section.getByRole("status")).toContainText("Clé « Clé virtuelle » inscrite.");
  await expect(section.getByText("Clé virtuelle", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Connexion" })).toBeVisible();
  await page.getByRole("button", { name: "Se connecter avec une clé d'accès" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Configuration" })).toBeVisible();

  // Retrait, confirmé en nommant la clé.
  await section.getByRole("button", { name: "Retirer la clé « Clé virtuelle »" }).click();
  const fenetre = page.getByRole("alertdialog", { name: "Retirer la clé « Clé virtuelle » ?" });
  await fenetre.getByRole("button", { name: "Retirer la clé « Clé virtuelle »" }).click();
  await expect(section.getByText("Aucune clé inscrite.")).toBeVisible();
});
