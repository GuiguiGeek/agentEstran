// Lot 7 : exigences transverses de l'interface vérifiées de bout en bout.
// EF-TDB-02 (mise à jour en direct sous 2 s) et EF-TDB-08 (français, thèmes clair et sombre).

import { expect, test } from "@playwright/test";

test("EF-TDB-02 une carte créée ailleurs apparaît en moins de 2 s", async ({ page }) => {
  await page.goto("/#/kanban");
  const colonne = page.getByRole("region", { name: /À faire/ });
  await expect(colonne).toBeVisible();
  const titre = `Carte venue d'ailleurs ${Date.now()}`;
  const reponse = await page.request.post("/api/agents/principal/cartes", {
    headers: { "X-Estran": "1" },
    data: { projet: "Essais", titre },
  });
  expect(reponse.status()).toBe(201);
  const debut = Date.now();
  await expect(colonne.getByRole("article", { name: titre })).toBeVisible({ timeout: 2000 });
  expect(Date.now() - debut).toBeLessThan(2000);
});

test("EF-TDB-08 interface en français, thèmes clair et sombre", async ({ page }) => {
  const fonds: string[] = [];
  for (const schema of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: schema });
    await page.goto("/#/");
    await expect(page.locator("html")).toHaveAttribute("lang", "fr");
    await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
    await expect(page.getByRole("navigation").first()).toContainText("Journal");
    await expect
      .poll(() =>
        page.evaluate(() => getComputedStyle(document.body).backgroundColor),
      )
      .not.toBe("");
    fonds.push(await page.evaluate(() => getComputedStyle(document.body).backgroundColor));
  }
  expect(fonds[0]).not.toBe(fonds[1]);
});

test("EF-RAG-12 tester une requête et voir la contribution de chaque niveau", async ({ page }) => {
  await page.goto("/#/observation/rag");
  const essai = page.getByRole("region", { name: "Tester une requête" });
  await expect(essai).toBeVisible();
  await essai.getByRole("textbox", { name: "Requête" }).fill("marée Douarnenez");
  await essai.getByRole("button", { name: "Chercher" }).click();
  await expect(essai.getByRole("status")).toContainText(/Contribution : Vectoriel \d+, Hashtags \d+, Plein texte \d+/);
  const premier = essai.getByRole("row").nth(1);
  await expect(premier.getByRole("rowheader")).toContainText("documents/marees.md");
  await expect(premier).toContainText("Plein texte");
});
