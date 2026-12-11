// Lot 5 (monitoring) : vues, alertes, propositions et tâches planifiées, au clavier.
// EF-ACC-06 (alternative textuelle des graphiques, ET-UI-02), EF-VIS-05, EF-VIS-11,
// EF-ALR-03 (alertes dans le tableau de bord), EF-TDB-01, EF-TDB-05.

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

async function ouvrir(page: Page, chemin: string, titre: string) {
  await page.goto(`/#${chemin}`);
  await expect(page.getByRole("heading", { level: 1, name: titre })).toBeVisible();
  await expect(page.getByText(/^Chargement/)).toHaveCount(0);
}

test("EF-ACC-06 chaque graphique a une description et un tableau des mêmes valeurs", async ({ page }) => {
  await ouvrir(page, "/couts", "Coûts");
  const dessin = page.getByRole("img", { name: /Dépenses par jour et par modèle\. Total/ });
  await expect(dessin).toBeVisible();
  await expect(dessin.locator("svg")).toHaveCount(1); // rendu ECharts en SVG
  const bouton = page.getByRole("button", { name: "Voir les données" });
  await expect(bouton).toHaveAttribute("aria-expanded", "false");
  await bouton.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Masquer les données" })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  const tableau = page.getByRole("table", { name: "Dépenses par jour et par modèle" });
  await expect(tableau.getByRole("columnheader", { name: "claude-standard" })).toBeVisible();
  await expect(tableau.getByRole("row")).toHaveCount(15); // en-tête + 14 jours
});

test("EF-VIS-05 coûts : budgets en jauges et totaux par agent et projet", async ({ page }) => {
  await ouvrir(page, "/couts", "Coûts");
  await expect(page.getByRole("meter", { name: "Toute l'installation, budget du jour" })).toBeVisible();
  await expect(page.getByRole("meter", { name: "Agent principal, budget du jour (tokens)" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Par projet" }).getByRole("row", { name: /Maison/ })).toBeVisible();
});

test("EF-VIS-11 machine : jauges du dernier relevé et courbes", async ({ page }) => {
  await ouvrir(page, "/machine", "Machine");
  for (const nom of ["Processeur", "Mémoire", "Disque des données", "Température"]) {
    await expect(page.getByRole("meter", { name: nom })).toBeVisible();
  }
  await expect(page.getByRole("img", { name: /Occupation de la machine/ })).toBeVisible();
  await expect(page.getByRole("img", { name: /Température du processeur/ })).toBeVisible();
});

test("EF-ALR-03 alertes affichées puis acquittées au clavier", async ({ page }) => {
  await ouvrir(page, "/alertes", "Alertes");
  await expect(page.getByRole("link", { name: "Alertes 3 ouvertes" })).toBeVisible();
  const critique = page.getByRole("article").filter({ hasText: "Agent muet : veilleur" });
  await expect(critique.getByText("Critique")).toBeVisible();
  await critique.getByRole("button", { name: "Acquitter : Agent muet : veilleur" }).focus();
  await page.keyboard.press("Enter");
  await expect(critique.getByText(/acquittée/)).toBeVisible();
  await expect(critique.getByRole("button", { name: /Acquitter/ })).toHaveCount(0);
  // Une alerte ponctuelle (budget) acquittée se résout.
  const budget = page.getByRole("article").filter({ hasText: "Budget à 82 %" });
  await budget.getByRole("button", { name: /Acquitter/ }).click();
  await expect(page.getByRole("heading", { name: "Alertes ouvertes (2)" })).toBeVisible();
  await expect(page.getByRole("table").getByRole("row", { name: /Disque presque plein/ })).toContainText("Résolue");
});

test("EF-TDB-05 propositions : accepter et refuser depuis l'interface", async ({ page }) => {
  await ouvrir(page, "/propositions", "Propositions");
  await expect(page.getByRole("heading", { name: "Proposer Luciole par défaut" })).toBeVisible();
  await expect(page.getByText(/issue du rapport « Veille : polices lisibles »/).first()).toBeVisible();
  await page.getByRole("button", { name: "Accepter : Proposer Luciole par défaut" }).click();
  await expect(page.getByRole("heading", { name: "Proposer Luciole par défaut" })).toHaveCount(0);
  await page.getByRole("button", { name: "Refuser : Tester Atkinson sur mobile" }).click();
  await expect(page.getByText("Aucune proposition en attente.")).toBeVisible();
  await ouvrir(page, "/kanban", "Travaux en cours");
  const afaire = page.getByRole("region", { name: /À faire/ });
  await expect(afaire.getByRole("article", { name: "Proposer Luciole par défaut" })).toBeVisible();
});

test("Tâches planifiées : liste, fiche et déclenchement manuel", async ({ page }) => {
  await ouvrir(page, "/planification", "Tâches planifiées");
  const tache = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: /revue-quotidienne/ }) });
  await expect(tache).toContainText("Tous les jours à 8 h (heure de Paris)");
  await tache.getByRole("link", { name: "revue-quotidienne" }).click();
  await expect(page).toHaveTitle("Tâche planifiée : revue-quotidienne – Estran");
  await page.getByText("Détails techniques").click();
  await expect(page.getByText("0,60 par mois")).toBeVisible();
  await page.getByRole("button", { name: "Lancer maintenant" }).click();
  await expect(page.getByRole("status").filter({ hasText: "« revue-quotidienne » déclenchée" })).toBeVisible();
});

test("EF-TDB-01 tableau de bord : vue d'ensemble et liens vers chaque vue", async ({ page }) => {
  await ouvrir(page, "/tableau-de-bord", "Tableau de bord");
  for (const titre of [/Alertes ouvertes/, "Agents", "Coûts du jour", "Machine", "À venir et à décider"]) {
    await expect(page.getByRole("heading", { level: 2, name: titre })).toBeVisible();
  }
  await expect(page.getByText(/proposition.* de la recherche proactive/)).toBeVisible();
  await expect(page.getByText(/revue-quotidienne/)).toBeVisible();
  await page.getByRole("link", { name: "Détail des coûts" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Coûts" })).toBeFocused();
});
