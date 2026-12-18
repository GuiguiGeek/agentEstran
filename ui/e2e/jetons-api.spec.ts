// Jetons d'API depuis la configuration (ADR 0096) : créer un jeton, le voir une seule fois,
// s'en servir sur /api/client, le retirer ; sans violation axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const REGLES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

test("ADR 0096 créer, utiliser puis retirer un jeton d'API", async ({ page, request }) => {
  await page.goto("/#/configuration");
  const section = page.getByRole("region", { name: "Jetons d'API" });
  await expect(section).toBeVisible();
  await section.getByRole("textbox", { name: /Nom du programme/ }).fill("Domotique");
  await section.getByRole("button", { name: "Créer un jeton" }).click();

  const affiche = page.getByRole("region", { name: "Jeton « Domotique »" });
  await expect(affiche).toBeVisible();
  const jeton = (await affiche.locator("code").textContent()) ?? "";
  expect(jeton).toMatch(/^estran_[A-Za-z0-9_-]{40,}$/);
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);

  const entete = { Authorization: `Bearer ${jeton}` };
  const presentation = await request.get("/api/client", { headers: entete });
  expect(presentation.status()).toBe(200);
  expect((await presentation.json()).client).toBe("Domotique");

  await affiche.getByRole("button", { name: "Masquer" }).click();
  await expect(affiche).toBeHidden();
  await section.getByRole("button", { name: "Retirer le jeton « Domotique »" }).click();
  const fenetre = page.getByRole("alertdialog", { name: "Retirer le jeton « Domotique » ?" });
  await fenetre.getByRole("button", { name: "Retirer le jeton « Domotique »" }).click();
  await expect(section.getByText("Aucun jeton.")).toBeVisible();
  expect((await request.get("/api/client", { headers: entete })).status()).toBe(401);
});
