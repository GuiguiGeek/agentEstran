// Point de sauvegarde bloqué par un secret probable (ADR 0058) : la page « Sauvegardes » le
// montre, sans la valeur, et lève le faux positif par son empreinte avant de réessayer.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const REGLES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const EMPREINTE = "5c6b31f95c1e91473e622c43010038d3483bc02dcf7a8d236b8453e31f070b30";

test("ADR 0058 un point bloqué est visible et le faux positif se lève", async ({ page }) => {
  let echec: object | null = {
    date: "2026-12-10T22:56:54.000000Z",
    nom: "fin de carte",
    type: "auto",
    declencheur: "fin_de_carte",
    agent: "yann",
    carte: "01M9FHT6TQM44AB2JTN18GZA2G",
    erreur: "Export bloqué : 2 secret(s) probable(s).",
    detections: [
      { chemin: "agents/yann/boucles/2026-12/tour.jsonl", ligne: 3, regle: "entropie élevée", empreinte: EMPREINTE },
      { chemin: "archive/sha256/1b/8954e4cf", ligne: 1, regle: "entropie élevée", empreinte: EMPREINTE },
    ],
    detections_total: 2,
  };
  const autorisees: string[][] = [];
  await page.route("**/api/sauvegardes", async (route) => {
    if (route.request().method() === "POST") {
      echec = null;
      await route.fulfill({ status: 201, json: { etiquette: "sauvegarde/x", resume: "3 fichiers" } });
    } else {
      await route.fulfill({ json: { disponible: true, points: [], echec } });
    }
  });
  await page.route("**/api/sauvegardes/autoriser", async (route) => {
    autorisees.push(route.request().postDataJSON().empreintes);
    await route.fulfill({ json: { ajoutees: 1 } });
  });

  await page.goto("/#/sauvegardes");
  const section = page.getByRole("region", { name: "Dernier point non créé" });
  await expect(section).toBeVisible();
  await expect(section).toContainText("Export bloqué");
  await expect(section.getByRole("table")).toContainText("tour.jsonl");
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);

  await section.getByRole("button", { name: /autoriser 1 empreinte et réessayer/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Point « fin de carte » créé" })).toBeVisible();
  expect(autorisees).toEqual([[EMPREINTE]]);
  await expect(page.getByRole("region", { name: "Dernier point non créé" })).toHaveCount(0);
});
