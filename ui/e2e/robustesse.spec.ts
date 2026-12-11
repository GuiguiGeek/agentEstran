// ADR 0053 : une page qui plante ne bloque plus l'interface, les erreurs sont expliquées
// (causes et résolutions) et les fréquences d'actualisation se règlent dans Apparence.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("une page dont le chargement échoue reste contenue, la navigation continue", async ({ page }) => {
  await page.route("**/assets/Graphique-*.js", (route) => route.abort());
  await page.goto("/#/machine");
  const alerte = page.getByRole("alert").filter({ hasText: "n'a pas pu s'afficher" });
  await expect(alerte).toBeVisible({ timeout: 10_000 });
  await expect(alerte).toContainText("Causes possibles");
  await expect(page.getByRole("button", { name: "Recharger la page" })).toBeVisible();
  await page.getByRole("navigation", { name: "Navigation principale" }).getByRole("link", { name: "Travaux en cours" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Travaux en cours" })).toBeVisible();
  await expect(page.getByRole("region", { name: /À faire/ })).toBeVisible();
});

test("une API injoignable donne les causes possibles et le détail technique", async ({ page }) => {
  await page.route("**/api/couts*", (route) => route.abort());
  await page.goto("/#/couts");
  const alerte = page.getByRole("alert").filter({ hasText: "Le cœur d'Estran ne répond pas." });
  await expect(alerte).toBeVisible();
  await expect(alerte.getByRole("listitem").first()).toContainText("Relancer le cœur");
  await alerte.getByText("Détail technique").click();
  await expect(alerte.locator("code")).toContainText("/api/couts");
  const axe = await new AxeBuilder({ page }).include("main").analyze();
  expect(axe.violations).toEqual([]);
});

test("les fréquences d'actualisation se règlent dans Apparence", async ({ page }) => {
  await page.goto("/#/apparence");
  const section = page.getByRole("region", { name: "Actualisation" });
  await expect(section).toBeVisible();
  const machine = section.getByRole("textbox", { name: "Machine" });
  await expect(machine).toHaveValue("15");
  const axe = await new AxeBuilder({ page }).include("main").analyze();
  expect(axe.violations).toEqual([]);
});
