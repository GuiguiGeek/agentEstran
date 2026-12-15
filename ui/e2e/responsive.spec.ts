// Interface adaptative et menu réductible (ADR 0082) : téléphone (barre du haut et tiroir),
// tablette (rail d'icônes), bureau (barre complète, réductible, choix mémorisé). RGAA 10.11
// (pas de défilement horizontal à 320 px), 10.13 (info-bulles), 12 (navigation).

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const REGLES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function sansViolation(page: Page) {
  const resultat = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(resultat.violations.map((v) => `${v.id} : ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("téléphone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("le contenu commence en haut de l'écran, la navigation est dans un tiroir", async ({ page }) => {
    await page.goto("/#/");
    await expect(page.getByRole("heading", { level: 1, name: "Accueil" })).toBeInViewport();
    expect(await page.locator("main").evaluate((m) => m.getBoundingClientRect().top)).toBeLessThan(120);
    await expect(page.getByRole("navigation", { name: "Navigation principale" })).toHaveCount(0);
    await sansViolation(page);

    const bouton = page.getByRole("button", { name: "Ouvrir le menu" });
    await bouton.click();
    const tiroir = page.getByRole("dialog", { name: "Menu" });
    await expect(tiroir.getByRole("link", { name: "Travaux en cours" })).toBeVisible();
    await sansViolation(page);
    // Échap referme et rend le focus au bouton.
    await page.keyboard.press("Escape");
    await expect(tiroir).toHaveCount(0);
    await expect(bouton).toBeFocused();
    // Suivre un lien referme le tiroir et place le focus sur le titre de la page.
    await bouton.click();
    await tiroir.getByRole("link", { name: "Travaux en cours" }).click();
    await expect(tiroir).toHaveCount(0);
    await expect(page.getByRole("heading", { level: 1, name: "Travaux en cours" })).toBeFocused();
  });

  test("kanban : colonnes repliables, celles qui avancent ouvertes", async ({ page }) => {
    await page.goto("/#/kanban");
    const aFaire = page.getByRole("button", { name: /^À faire/ });
    const enCours = page.getByRole("button", { name: /^En cours/ });
    await expect(aFaire).toHaveAttribute("aria-expanded", "false");
    await expect(enCours).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("article", { name: "Rédiger l'ADR de l'interface" })).toBeVisible();
    await expect(page.getByRole("article", { name: "Indexer le dépôt" })).toBeHidden();
    await aFaire.click();
    await expect(aFaire).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("article", { name: "Indexer le dépôt" })).toBeVisible();
  });
});

test.describe("320 px de large (RGAA 10.11)", () => {
  test.use({ viewport: { width: 320, height: 640 } });

  for (const chemin of ["/", "/kanban", "/planification", "/connaissances", "/agents", "/parametres", "/conversations"]) {
    test(`pas de défilement horizontal : ${chemin}`, async ({ page }) => {
      await page.goto(`/#${chemin}`);
      await expect(page.locator("h1")).toBeVisible();
      await expect(page.getByText(/^Chargement/)).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    });
  }
});

test.describe("tablette", () => {
  test.use({ viewport: { width: 900, height: 1000 } });

  test("rail d'icônes par défaut, libellés en nom accessible et en info-bulle", async ({ page }) => {
    await page.goto("/#/kanban");
    const nav = page.getByRole("navigation", { name: "Navigation principale" });
    const lien = nav.getByRole("link", { name: "Travaux en cours" });
    await expect(lien).toHaveAttribute("aria-current", "page");
    await expect(lien).toHaveText("");
    await expect(page.getByRole("button", { name: "Déplier le menu" })).toBeVisible();
    await lien.focus();
    await expect(page.getByRole("tooltip", { name: "Travaux en cours" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("tooltip")).toHaveCount(0);
    await sansViolation(page);
  });
});

test.describe("bureau", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test("menu réductible, choix mémorisé dans le navigateur", async ({ page }) => {
    await page.goto("/#/");
    const nav = page.getByRole("navigation", { name: "Navigation principale" });
    await expect(nav.getByRole("link", { name: "Agents" })).toHaveText("Agents");
    await page.getByRole("button", { name: "Réduire le menu" }).click();
    await expect(nav.getByRole("link", { name: "Agents" })).toHaveText("");
    await expect(page.getByRole("link", { name: "Toutes les conversations" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("button", { name: "Déplier le menu" })).toBeVisible();
    await sansViolation(page);
    await page.getByRole("button", { name: "Déplier le menu" }).click();
    await expect(nav.getByRole("link", { name: "Agents" })).toHaveText("Agents");
    expect(await page.evaluate(() => localStorage.getItem("estran.menu"))).toBe("deplie");
  });
});
