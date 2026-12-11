// Recette du lot 1 (étape 1.10) : exigences d'accessibilité que les autres suites ne
// couvraient pas explicitement. EF-ACC-07, EF-ACC-08, EF-ACC-09.

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const PAGES = [
  { chemin: "/tableau-de-bord", titre: "Tableau de bord" },
  { chemin: "/", titre: "Accueil" },
  { chemin: "/agents", titre: "Agents" },
  { chemin: "/kanban", titre: "Travaux en cours" },
  { chemin: "/propositions", titre: "Propositions" },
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
  { chemin: "/sauvegardes", titre: "Sauvegardes" },
  { chemin: "/apparence", titre: "Apparence" },
];

async function ouvrir(page: Page, chemin: string, titre: string) {
  await page.goto(`/#${chemin}`);
  await expect(page.getByRole("heading", { level: 1, name: titre })).toBeVisible();
  await expect(page.getByText(/^Chargement/)).toHaveCount(0);
}

// EF-ACC-08 : utilisable en largeur de 320 px (équivaut à un zoom de 400 % sur 1280 px, donc
// couvre aussi le zoom à 200 %) sans défilement horizontal (RGAA 10.11).
for (const { chemin, titre } of PAGES) {
  test(`EF-ACC-08 ${titre} à 320 px sans défilement horizontal`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await ouvrir(page, chemin, titre);
    const debord = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(debord, `${titre} déborde de ${debord} px`).toBeLessThanOrEqual(0);
  });
}

// EF-ACC-07 : le réglage « réduire les animations » du système est respecté.
test("EF-ACC-07 animations réduites : aucune transition ni animation en cours", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await ouvrir(page, "/kanban", "Travaux en cours");
  await page.getByRole("button", { name: "Nouvelle carte" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  const durees = await page.evaluate(() => {
    const longues: string[] = [];
    for (const element of Array.from(document.querySelectorAll("*"))) {
      const style = getComputedStyle(element);
      for (const valeur of [style.transitionDuration, style.animationDuration]) {
        if (valeur.split(",").some((d) => parseFloat(d) > 0.01)) {
          longues.push(`${element.tagName.toLowerCase()}.${element.className} : ${valeur}`);
        }
      }
    }
    return longues;
  });
  expect(durees).toEqual([]);
});

// EF-ACC-09 : une erreur de formulaire est reliée à son champ et dit quoi corriger.
test("EF-ACC-09 erreur reliée au champ obligatoire vide", async ({ page }) => {
  await ouvrir(page, "/kanban", "Travaux en cours");
  await page.getByRole("button", { name: "Nouvelle carte" }).click();
  const fenetre = page.getByRole("dialog");
  await fenetre.getByRole("button", { name: "Créer la carte" }).click();
  const titre = fenetre.getByRole("textbox", { name: /Titre/ });
  await expect(titre).toHaveAttribute("aria-invalid", "true");
  // Le message est l'une des descriptions accessibles du champ, donc lu avec lui.
  const description = await titre.evaluate((champ) =>
    (champ.getAttribute("aria-describedby") ?? "")
      .split(" ")
      .map((id) => document.getElementById(id)?.textContent ?? "")
      .join(" ")
      .trim(),
  );
  expect(description).not.toBe("");
  await expect(fenetre).toBeVisible();
});

// EF-SAV-03 et EF-SAV-04 : créer un point nommé en un clic, le voir dans la liste, comparer.
test("EF-SAV-03 EF-SAV-04 créer un point puis comparer deux points, au clavier", async ({ page }) => {
  await ouvrir(page, "/sauvegardes", "Sauvegardes");
  const liste = page.getByRole("table");
  await expect(liste.getByRole("row")).toHaveCount(3); // en-tête et deux points de démonstration
  await page.getByRole("textbox", { name: /Nom du point/ }).fill("Avant essai");
  await page.getByRole("button", { name: "Créer le point" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "Point « Avant essai » créé" })).toBeVisible();
  await expect(liste.getByRole("row")).toHaveCount(4);
  await expect(liste.getByRole("cell", { name: "Avant essai" })).toBeVisible();

  await page.getByRole("button", { name: "Comparer" }).click();
  await expect(page.getByText(/Aucune différence|Modifié|Ajouté|Supprimé/).first()).toBeVisible();
});
