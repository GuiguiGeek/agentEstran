// Équipage et kanban de tous les agents (ADR 0083) : ce que fait chaque agent, dans la barre
// latérale, le rail et la barre du haut du téléphone ; filtre par agent du kanban.

import { expect, test } from "@playwright/test";

test("la barre latérale dit ce que fait chaque agent et mène à sa tâche", async ({ page }) => {
  await page.goto("/#/");
  const equipage = page.getByRole("region", { name: "Équipage : 1 au travail sur 2" });
  const principal = equipage.getByRole("link", { name: /^principal/ });
  await expect(principal).toContainText("Commence");
  await expect(principal).toContainText("Au travail");
  // Un agent suspendu le dit, plutôt que « Au repos ».
  await expect(equipage.getByRole("link", { name: /^veilleur/ })).toContainText("Suspendu");
  await principal.click();
  await expect(page).toHaveURL(/#\/conversation\//);
});

test("rail : une pastille par agent, le détail en nom accessible", async ({ page }) => {
  await page.goto("/#/");
  await page.getByRole("button", { name: "Réduire le menu" }).click();
  const pastille = page.getByRole("link", { name: "principal : Commence, tâche « Rédiger l'ADR de l'interface »" });
  await pastille.focus();
  await expect(page.getByRole("tooltip", { name: "principal : Commence" })).toBeVisible();
});

test.describe("téléphone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("le résumé de l'équipage ouvre le menu", async ({ page }) => {
    await page.goto("/#/");
    await page.getByRole("button", { name: "Équipage : 1 au travail" }).click();
    await expect(
      page.getByRole("dialog", { name: "Menu" }).getByRole("region", { name: /^Équipage/ }),
    ).toBeVisible();
  });
});

test("kanban : tous les agents par défaut, filtre par agent", async ({ page }) => {
  await page.goto("/#/kanban");
  const filtre = page.getByRole("group", { name: "Agents" });
  const tous = filtre.getByRole("button", { name: /^Tous les agents/ });
  await expect(tous).toHaveAttribute("aria-pressed", "true");
  const carte = page.getByRole("article", { name: "Rédiger l'ADR de l'interface" });
  await expect(carte).toContainText("principal · Estran");
  await filtre.getByRole("button", { name: /^veilleur/ }).click();
  await expect(carte).toHaveCount(0);
  await filtre.getByRole("button", { name: /^principal/ }).click();
  await expect(carte).toBeVisible();
  await expect(carte).not.toContainText("principal · Estran");
});
