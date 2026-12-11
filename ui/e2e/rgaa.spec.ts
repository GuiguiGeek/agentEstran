// Audit RGAA 4.1.2 (EF-ACC-10, ADR 0051) : critères vérifiés automatiquement en plus d'axe-core.
// Chaque test cite les critères de docs/accessibilite/grille-rgaa-4.1.2.yaml qu'il prouve.

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const PAGES = [
  { chemin: "/tableau-de-bord", titre: "Tableau de bord" },
  { chemin: "/", titre: "Accueil" },
  { chemin: "/agents", titre: "Agents" },
  { chemin: "/kanban", titre: "Travaux en cours" },
  { chemin: "/bible", titre: "Bible des projets" },
  { chemin: "/connaissances", titre: "Connaissances" },
  { chemin: "/alertes", titre: "Alertes" },
  { chemin: "/couts", titre: "Coûts" },
  { chemin: "/observation/chronologie", titre: "Observation : Chronologie" },
  { chemin: "/journal", titre: "Journal" },
  { chemin: "/configuration/budgets", titre: "Configuration : Budgets" },
  { chemin: "/accessibilite", titre: "Déclaration d'accessibilité" },
];

async function ouvrir(page: Page, chemin: string, titre: string) {
  await page.goto(`/#${chemin}`);
  await expect(page.getByRole("heading", { level: 1, name: titre })).toBeVisible();
  await expect(page.getByText(/^Chargement/)).toHaveCount(0);
}

// WCAG 1.4.12 : interlignage 1,5, paragraphes 2 em, lettres 0,12 em, mots 0,16 em.
const ESPACEMENT = `
  * { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; }
  p { margin-bottom: 2em !important; }
`;

for (const { chemin, titre } of PAGES) {
  test(`RGAA 10.12 ${titre} : espacement du texte redéfini sans perte`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await ouvrir(page, chemin, titre);
    await page.addStyleTag({ content: ESPACEMENT });
    const pertes = await page.evaluate(() => {
      const coupes: string[] = [];
      for (const element of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
        if (element.closest(".visuellement-cache, [aria-hidden='true'], svg, canvas")) continue;
        if (!element.offsetParent || !element.textContent?.trim()) continue;
        const style = getComputedStyle(element);
        const cache = (o: string) => o === "hidden" || o === "clip";
        const deborde =
          (cache(style.overflowX) && element.scrollWidth > element.clientWidth + 1) ||
          (cache(style.overflowY) && element.scrollHeight > element.clientHeight + 1);
        if (deborde) coupes.push(`${element.tagName.toLowerCase()}.${element.className}`);
      }
      const horizontal = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      if (horizontal > 0) coupes.push(`page : ${horizontal} px de débordement`);
      return coupes;
    });
    expect(pertes, `${titre} : texte coupé`).toEqual([]);
  });
}

test("RGAA 12.1 12.3 12.4 plan du site depuis le pied de chaque page", async ({ page }) => {
  for (const { chemin, titre } of PAGES.slice(0, 3)) {
    await ouvrir(page, chemin, titre);
    await expect(page.getByRole("contentinfo").getByRole("link", { name: "Plan du site" })).toBeVisible();
  }
  await page.getByRole("contentinfo").getByRole("link", { name: "Plan du site" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Plan du site" })).toBeFocused();
  await expect(page).toHaveTitle("Plan du site – Estran");
  const plan = page.getByRole("main");
  // Toutes les entrées de la navigation principale, et les sous-pages.
  const navigation = await page
    .getByRole("navigation", { name: "Navigation principale" })
    .getByRole("link")
    .allTextContents();
  for (const intitule of navigation) {
    await expect(plan.getByRole("link", { name: intitule.replace(/\s*\d+ (alertes )?ouvertes$/, ""), exact: true }).first()).toBeVisible();
  }
  await expect(plan.getByRole("link", { name: "Flux du kanban" })).toBeVisible();
  await expect(plan.getByRole("link", { name: "Budgets" })).toBeVisible();
  await plan.getByRole("link", { name: "Budgets" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Configuration : Budgets" })).toBeVisible();
});

test("EF-ACC-10 déclaration d'accessibilité liée depuis chaque page", async ({ page }) => {
  await ouvrir(page, "/kanban", "Travaux en cours");
  await page.getByRole("contentinfo").getByRole("link", { name: /^Accessibilité : / }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Déclaration d'accessibilité" })).toBeFocused();
  for (const section of ["État de conformité", "Résultats provisoires", "Retour d'information et contact", "Voies de recours"]) {
    await expect(page.getByRole("heading", { level: 2, name: section })).toBeVisible();
  }
});

test("RGAA 10.13 l'infobulle d'un graphique se masque par Échap", async ({ page }) => {
  await ouvrir(page, "/couts", "Coûts");
  const dessin = page.locator(".graphique-dessin").first();
  await dessin.hover();
  const infobulle = page.locator(".graphique div[style*='z-index: 9999999']").first();
  await expect(infobulle).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(infobulle).toBeHidden();
});

test("RGAA 11.6 11.13 groupes nommés, identifiant de la boîte e-mail rempli automatiquement", async ({ page }) => {
  await ouvrir(page, "/configuration/estran", "Configuration : Installation et canaux");
  await expect(page.getByRole("group", { name: "Canaux", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Définir canaux" }).click();
  await page.getByText("Email", { exact: true }).click();
  await page.getByRole("button", { name: "Définir email" }).click();
  await expect(page.getByRole("textbox", { name: "Utilisateur" })).toHaveAttribute("autocomplete", "username");
  await expect(page.getByRole("textbox", { name: "Adresse", exact: true })).toHaveAttribute("autocomplete", "email");
});
