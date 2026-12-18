// ET-ACC-02 : axe-core sur chaque écran et chaque thème livré, zéro violation. Couvre la part
// automatisable d'EF-ACC-01 (RGAA), EF-ACC-03 (intitulés, rôles, états) et EF-ACC-04 (contrastes).
// Les thèmes sont lus dans le dossier des thèmes livrés : un nouveau thème est testé
// automatiquement.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const DOSSIER_THEMES = fileURLToPath(new URL("../../src/estran/themes/livres", import.meta.url));
const THEMES = readdirSync(DOSSIER_THEMES, { withFileTypes: true })
  .filter((e) => e.isDirectory())
  .map((e) => e.name)
  .sort();

const PAGES = [
  { chemin: "/tableau-de-bord", titre: "Tableau de bord" },
  { chemin: "/", titre: "Accueil" },
  { chemin: "/conversations", titre: "Conversations" },
  { chemin: "/agents", titre: "Agents" },
  { chemin: "/parametres", titre: "Paramètres et technique" },
  { chemin: "/kanban", titre: "Travaux en cours" },
  { chemin: "/propositions", titre: "Propositions" },
  { chemin: "/bible", titre: "Bible des projets" },
  { chemin: "/connaissances", titre: "Connaissances" },
  { chemin: "/planification", titre: "Tâches planifiées" },
  { chemin: "/alertes", titre: "Alertes" },
  { chemin: "/couts", titre: "Coûts" },
  { chemin: "/machine", titre: "Machine" },
  { chemin: "/observation/composants", titre: "Observation : Carte des composants" },
  { chemin: "/observation/chronologie", titre: "Observation : Chronologie" },
  { chemin: `/observation/trace/${"1".padStart(32, "0")}`, titre: "Observation : Détail d'une boucle" },
  { chemin: "/observation/contexte", titre: "Observation : Contexte" },
  { chemin: "/observation/routage", titre: "Observation : Routage" },
  { chemin: "/observation/memoire", titre: "Observation : Mémoire" },
  { chemin: "/observation/rag", titre: "Observation : RAG" },
  { chemin: "/observation/kanban", titre: "Observation : Flux du kanban" },
  { chemin: "/observation/inter-agents", titre: "Observation : Inter-agents" },
  { chemin: "/journal", titre: "Journal" },
  { chemin: "/debogage/entrees", titre: "Débogage : Journaux" },
  { chemin: "/debogage/niveaux", titre: "Débogage : Niveaux" },
  { chemin: "/debogage/fichiers", titre: "Débogage : Fichiers" },
  { chemin: "/sauvegardes", titre: "Sauvegardes" },
  { chemin: "/emplacement", titre: "Emplacement des données" },
  { chemin: "/telephone", titre: "Accès depuis le téléphone" },
  { chemin: "/apparence", titre: "Apparence" },
  { chemin: "/configuration", titre: "Configuration" },
  { chemin: "/configuration/budgets", titre: "Configuration : Budgets" },
  { chemin: "/configuration/agents", titre: "Configuration : Agents" },
  { chemin: "/configuration/planification", titre: "Configuration : Tâches planifiées" },
  { chemin: "/configuration/modeles", titre: "Configuration : Registre de modèles" },
  { chemin: "/plan", titre: "Plan du site" },
  { chemin: "/accessibilite", titre: "Déclaration d'accessibilité" },
];

// WCAG 2.2 A et AA : le socle commun au RGAA 4.1.2.
const REGLES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function verifier(page: Page, contexte: string) {
  const resultat = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  const lisible = resultat.violations.map(
    (v) => `${v.id} (${v.impact}) : ${v.help}\n  ${v.nodes.map((n) => n.target.join(" ")).join("\n  ")}`,
  );
  expect(lisible, `${contexte}\n${lisible.join("\n")}`).toEqual([]);
}

async function ouvrir(page: Page, chemin: string, titre: string, params = "") {
  await page.goto(`/${params}#${chemin}`);
  await expect(page.getByRole("heading", { level: 1, name: titre })).toBeVisible();
  // Attendre la fin des chargements (plus aucun « Chargement… » à l'écran).
  await expect(page.getByText(/^Chargement/)).toHaveCount(0);
  // La feuille du thème est chargée quand les jetons sont appliqués.
  await expect
    .poll(() =>
      page.evaluate(() =>
        getComputedStyle(document.documentElement).getPropertyValue("--estran-couleur-fond"),
      ),
    )
    .not.toBe("");
}

for (const theme of THEMES) {
  for (const { chemin, titre } of PAGES) {
    test(`${titre} – thème ${theme}`, async ({ page }) => {
      await ouvrir(page, chemin, titre, `?theme=${theme}`);
      await verifier(page, `${titre}, thème ${theme}`);
    });
  }
}

for (const schema of ["clair", "sombre"]) {
  test(`Kanban – thème du système, schéma ${schema}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: schema === "sombre" ? "dark" : "light" });
    await ouvrir(page, "/kanban", "Travaux en cours");
    await verifier(page, `Kanban, système ${schema}`);
  });
}

for (const police of ["lisibilite", "dyslexie"]) {
  test(`Agents – police ${police}`, async ({ page }) => {
    await ouvrir(page, "/", "Accueil", `?police=${police}`);
    const famille = await page.evaluate(() => getComputedStyle(document.body).fontFamily);
    expect(famille).toContain(police === "dyslexie" ? "OpenDyslexic" : "Luciole");
    await verifier(page, `Agents, police ${police}`);
  });
}

test("Contraste élevé du système", async ({ page }) => {
  await page.emulateMedia({ contrast: "more" });
  await ouvrir(page, "/journal", "Journal");
  await verifier(page, "Journal, contraste élevé");
});

test("Fenêtre de création de carte", async ({ page }) => {
  await ouvrir(page, "/kanban", "Travaux en cours");
  await page.getByRole("button", { name: "Nouvelle carte" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await verifier(page, "Fenêtre de création de carte");
});

test("Liste déroulante ouverte", async ({ page }) => {
  await ouvrir(page, "/apparence", "Apparence");
  await page.getByRole("button", { name: /Thème de l'interface/ }).click();
  await expect(page.getByRole("listbox")).toBeVisible();
  await verifier(page, "Liste des thèmes ouverte");
});

test("Tableau des données d'un graphique ouvert", async ({ page }) => {
  await ouvrir(page, "/couts", "Coûts");
  await page.getByRole("button", { name: "Voir les données" }).click();
  await expect(page.getByRole("table", { name: "Dépenses par jour et par modèle" })).toBeVisible();
  await verifier(page, "Coûts, données du graphique");
});

test("Machine en thème sombre du système", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await ouvrir(page, "/machine", "Machine");
  await verifier(page, "Machine, sombre");
});
