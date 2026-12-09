// Dépôt distant du dépôt d'état depuis l'interface (EF-VER-07, ADR 0041) : relier un dossier,
// recevoir la phrase de récupération, envoyer, le tout au clavier et sans violation axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const REGLES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

test("EF-VER-07 relier le dépôt d'état à un dossier puis l'envoyer", async ({ page }) => {
  const dossier = join(mkdtempSync(join(tmpdir(), "estran-e2e-")), "distant");
  await page.goto("/#/sauvegardes");
  await expect(page.getByRole("heading", { level: 2, name: "Dépôt distant" })).toBeVisible();

  await page.getByRole("textbox", { name: /Adresse du dépôt/ }).fill(dossier);
  const jeton = page.getByLabel(/Jeton d'accès GitHub/);
  await expect(jeton).toHaveAttribute("type", "password");
  await page.getByText("Après chaque point de sauvegarde").click();
  await expect(page.getByRole("radio", { name: /Après chaque point/ })).toBeChecked();
  await page.getByRole("button", { name: "Vérifier et relier" }).focus();
  await page.keyboard.press("Enter");

  await expect(page.getByRole("status").filter({ hasText: "Dépôt relié" })).toBeVisible();
  const phrase = page.getByRole("region", { name: "Phrase de récupération" });
  await expect(phrase).toBeVisible();
  await expect(phrase.locator("code")).toHaveText(/^([A-Z2-7]{4}-){13}[A-Z2-7]{4}$/);
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);

  await page.getByRole("button", { name: "Envoyer maintenant" }).click();
  await expect(page.getByRole("status").filter({ hasText: /Envoyé|déjà à jour/ })).toBeVisible();
  await expect(page.getByText("Après chaque point de sauvegarde")).toBeVisible();

  await page.setViewportSize({ width: 320, height: 640 });
  const debord = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(debord).toBeLessThanOrEqual(0);
});
