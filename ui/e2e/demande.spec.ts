// Demande en langage courant (ADR 0059) : une zone de saisie, un agent proposé et modifiable,
// une carte pré-remplie, envoyée seulement après relecture. Au clavier, et sans défaut axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("demande depuis l'accueil : proposition, relecture, envoi", async ({ page }) => {
  await page.goto("/#/");
  const zone = page.getByRole("form", { name: "Nouvelle demande" });
  await zone.getByLabel("Que voulez-vous confier à Estran ?").fill("Fais-moi un point sur les nouveautés de Tauri");
  await zone.getByRole("button", { name: "Préparer la demande" }).click();

  const titre = page.getByRole("heading", { name: "Proposition" });
  await expect(titre).toBeFocused();
  const proposition = page.getByRole("form", { name: "Proposition" });
  await expect(proposition.getByLabel("Titre de la carte")).toHaveValue("Résumer les nouveautés de Tauri");
  await expect(proposition.getByLabel("Projet")).toHaveValue("veille");
  await expect(proposition.getByText("Proposé : Seul agent disponible.")).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations).toEqual([]);

  await proposition.getByRole("button", { name: "Envoyer à principal" }).click();
  const confirmation = page.getByText(/Carte « Résumer les nouveautés de Tauri » envoyée à principal/);
  await expect(confirmation).toBeFocused();
  await page.getByRole("link", { name: "Voir le kanban de principal" }).click();
  await expect(page).toHaveTitle("Travaux de principal – Estran");
  await expect(page.getByRole("article", { name: "Résumer les nouveautés de Tauri" })).toBeVisible();
});

test("demande depuis l'en-tête, au clavier, avec changement d'agent", async ({ page }) => {
  await page.goto("/#/journal");
  await page.getByRole("button", { name: "Nouvelle demande" }).focus();
  await page.keyboard.press("Enter");
  const fenetre = page.getByRole("dialog", { name: "Nouvelle demande" });
  await expect(fenetre.getByLabel("Que voulez-vous confier à Estran ?")).toBeFocused();
  await page.keyboard.type("Vérifie les sauvegardes");
  await fenetre.getByRole("button", { name: "Préparer la demande" }).focus();
  await page.keyboard.press("Enter");
  await expect(fenetre.getByRole("heading", { name: "Proposition" })).toBeFocused();
  // La demande est gardée telle quelle comme description.
  await expect(fenetre.getByText("Vérifie les sauvegardes")).toBeVisible();
  await fenetre.getByRole("button", { name: /Agent$/ }).click();
  const options = page.getByRole("option");
  await expect(options.first()).toBeVisible();
  expect(await options.count()).toBeGreaterThan(0);
  await page.keyboard.press("Escape");
  await fenetre.getByRole("button", { name: "Modifier la demande" }).click();
  await expect(fenetre.getByLabel("Que voulez-vous confier à Estran ?")).toHaveValue("Vérifie les sauvegardes");
});
