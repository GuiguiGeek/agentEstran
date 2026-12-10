// Débogage (ADR 0054) : journaux de tous les processus filtrables par niveau, composant,
// processus, texte et trace ; niveaux changés à chaud ; fichiers de journaux.

import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  // Une semaine, tous les niveaux : les entrées de démonstration ont jusqu'à 30 min.
  await page.addInitScript(() =>
    sessionStorage.setItem(
      "estran:filtres-debogage",
      JSON.stringify({ minutes: 10080, niveaux: ["TRACE", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] }),
    ),
  );
});

test("journaux : tous les niveaux, filtre par niveau, détail et trace", async ({ page }) => {
  await page.goto("/#/debogage");
  await expect(page.getByRole("heading", { level: 1, name: "Débogage : Journaux" })).toBeVisible();
  const tableau = page.getByRole("table");
  await expect(tableau.getByRole("row")).toHaveCount(7); // en-tête + 6 entrées
  await expect(tableau.getByText("WARN", { exact: true })).toBeVisible();

  // Niveaux : on ne garde que ERROR et CRITICAL.
  for (const n of ["TRACE", "DEBUG", "INFO", "WARN"]) {
    await page.getByRole("group", { name: "Niveaux" }).getByText(n, { exact: true }).click();
    await expect(page.getByRole("checkbox", { name: n, exact: true })).not.toBeChecked();
  }
  await expect(tableau.getByRole("row")).toHaveCount(3);

  // Détail : pile d'appels, puis tout ce qui touche la trace.
  await page.getByText("Détails et pile d'appels").click();
  await expect(page.getByText("FileNotFoundError: notes.md")).toBeVisible();
  await page.getByRole("button", { name: "Tout ce qui touche cette trace" }).click();
  await expect(page.getByRole("textbox", { name: "Trace" })).toHaveValue("1".padStart(32, "0"));
  await expect(tableau.getByRole("cell", { name: /^Outil lire_fichier en échec/ })).toBeVisible();
  await expect(tableau.getByRole("cell", { name: /^Superviseur démarré/ })).toHaveCount(0);
});

test("journaux : recherche de texte et composant par préfixe", async ({ page }) => {
  await page.goto("/#/debogage/entrees");
  await page.getByRole("combobox", { name: "Composant" }).fill("estran.api");
  await page.getByRole("button", { name: "Appliquer" }).click();
  const tableau = page.getByRole("table");
  await expect(tableau.getByRole("row")).toHaveCount(3);
  await page.getByRole("combobox", { name: "Composant" }).fill("");
  await page.getByRole("textbox", { name: "Texte cherché" }).fill("passerelle");
  await page.getByRole("button", { name: "Appliquer" }).click();
  await expect(tableau.getByRole("row")).toHaveCount(2);
  await expect(page.getByRole("link", { name: /Exporter ces entrées/ })).toHaveAttribute("href", /texte=passerelle/);
});

test("niveaux : passer un composant en DEBUG pour une heure, puis revenir", async ({ page }) => {
  await page.goto("/#/debogage/niveaux");
  await page.getByRole("combobox", { name: "Composant" }).fill("estran.boucle");
  await page.getByRole("button", { name: "Appliquer" }).click();
  await expect(page.getByText(/^estran\.boucle : DEBUG pendant 1 heure/)).toBeVisible();
  const ligne = page.getByRole("row", { name: /estran\.boucle.*Changé à chaud/ });
  await expect(ligne).toBeVisible();
  await ligne.getByRole("button", { name: /Revenir à la configuration/ }).click();
  await expect(page.getByRole("row", { name: /estran\.boucle.*Changé à chaud/ })).toHaveCount(0);
});

test("fichiers : le journal de l'application de bureau est lisible", async ({ page }) => {
  await page.goto("/#/debogage/fichiers");
  await page.getByRole("button", { name: /Fichier$/ }).click();
  await page.getByRole("option", { name: /bureau\.log/ }).click();
  await expect(page.getByRole("region", { name: /bureau\.log/ })).toContainText("Cœur prêt sur");
});
