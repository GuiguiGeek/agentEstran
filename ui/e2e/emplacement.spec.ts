// Emplacement des données (ADR 0078) : chemin affiché, dossier refusé puis accepté, demande de
// déplacement notée et annulée, le tout au clavier et sans violation axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const REGLES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

test("ADR 0078 choisir un autre emplacement pour les données", async ({ page }) => {
  const parent = mkdtempSync(join(tmpdir(), "estran-e2e-emplacement-"));
  const occupe = join(parent, "occupe");
  mkdirSync(occupe);
  writeFileSync(join(occupe, "autre.txt"), "déjà là");

  await page.goto("/#/parametres");
  await page.locator("#contenu").getByRole("link", { name: "Emplacement des données" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Emplacement des données" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "Emplacement actuel" })).toBeVisible();
  await expect(page.locator("code.chemin")).toHaveText(/estran-demo-/);
  await expect(page.getByRole("button", { name: "Ouvrir le dossier" })).toBeVisible();

  // Dossier non vide : refusé, avec la raison. (D'autres disques peuvent être proposés.)
  await page.getByText("Autre dossier", { exact: true }).click();
  await page.getByRole("textbox", { name: /Dossier/ }).fill(occupe);
  await page.getByRole("button", { name: "Vérifier ce dossier" }).click();
  await expect(page.getByRole("status").filter({ hasText: "ne convient pas" })).toContainText("n'est pas vide");

  // Nouveau dossier : accepté, puis demande notée (sans superviseur : relance à faire soi-même).
  const cible = join(parent, "nouveau", "Estran");
  await page.getByRole("textbox", { name: /Dossier/ }).fill(cible);
  await page.getByRole("button", { name: "Vérifier ce dossier" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "convient" })).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  await page.getByRole("button", { name: "Déplacer les données ici" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Déplacement demandé" })).toContainText(
    "relancez Estran",
  );

  // La demande apparaît, et s'annule.
  await page.reload();
  await expect(page.getByText("prévu au prochain lancement")).toBeVisible();
  await page.getByRole("button", { name: "Annuler ce déplacement" }).click();
  await expect(page.getByText("prévu au prochain lancement")).toHaveCount(0);
});
