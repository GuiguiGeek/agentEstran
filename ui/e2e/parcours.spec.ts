// Parcours au clavier seul : les fonctions clés sont utilisables sans souris (RGAA 7.3, 12.13).
// EF-ACC-02 (clavier, focus visible), EF-KAN-05 (créer, bloquer, annuler une carte) et
// EF-KAN-09 (kanban consultable et modifiable depuis le tableau de bord).

import { expect, test } from "@playwright/test";

test("lien d'évitement puis navigation principale", async ({ page }) => {
  await page.goto("/#/");
  await expect(page).toHaveTitle("Accueil – Estran");
  await page.keyboard.press("Tab");
  const evitement = page.getByRole("link", { name: "Aller au contenu" });
  await expect(evitement).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#contenu")).toBeFocused();

  const navigation = page.getByRole("navigation", { name: "Navigation principale" });
  await navigation.getByRole("link", { name: "Connaissances" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveTitle("Connaissances – Estran");
  await expect(page.getByRole("heading", { level: 1, name: "Connaissances" })).toBeFocused();
  await expect(navigation.getByRole("link", { name: "Connaissances" })).toHaveAttribute("aria-current", "page");

  // La partie technique est rangée sous « Paramètres et technique » (ADR 0064).
  await expect(navigation.getByRole("link", { name: "Journal" })).toHaveCount(0);
  await navigation.getByRole("link", { name: /Paramètres et technique/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Paramètres et technique" })).toBeFocused();
  await navigation.getByRole("link", { name: "Journal" }).click();
  await expect(page).toHaveTitle("Journal – Estran");
  await expect(navigation.getByRole("link", { name: "Journal" })).toHaveAttribute("aria-current", "page");
});

test("créer une carte puis la bloquer, au clavier", async ({ page }) => {
  await page.goto("/#/kanban");
  await page.getByRole("button", { name: "Nouvelle carte" }).focus();
  await page.keyboard.press("Enter");
  const fenetre = page.getByRole("dialog");
  await expect(fenetre).toBeVisible();
  // Le titre d'abord (ADR 0063) ; le projet est prérempli avec le premier projet de l'agent.
  await expect(fenetre.getByRole("textbox", { name: "Titre" })).toBeFocused();
  await page.keyboard.type("Carte créée au clavier");
  await expect(fenetre.getByRole("combobox", { name: "Projet" })).not.toHaveValue("");
  await fenetre.getByRole("button", { name: "Créer la carte" }).focus();
  await page.keyboard.press("Enter");
  await expect(fenetre).toBeHidden();

  const colonne = page.getByRole("region", { name: /À faire/ });
  const carte = colonne.getByRole("article", { name: "Carte créée au clavier" });
  await expect(carte).toBeVisible();
  await carte.getByRole("button", { name: /^Actions de/ }).focus();
  await page.keyboard.press("Enter");
  const menu = page.getByRole("menu");
  await expect(menu).toBeVisible();
  await menu.getByRole("menuitem", { name: "Bloqué" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("region", { name: /Bloqué/ }).getByRole("article", { name: "Carte créée au clavier" }),
  ).toBeVisible();
});

test("annuler une carte demande confirmation", async ({ page }) => {
  await page.goto("/#/kanban");
  const carte = page.getByRole("article", { name: "Ajouter la police Luciole" });
  await carte.getByRole("button", { name: /^Actions de/ }).click();
  await page.getByRole("menuitem", { name: "Annulé" }).click();
  const alerte = page.getByRole("alertdialog");
  await expect(alerte).toBeVisible();
  await expect(alerte.getByRole("button", { name: "Garder la carte" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(alerte).toBeHidden();
  await expect(page.getByRole("region", { name: /À faire/ }).getByRole("article", { name: "Ajouter la police Luciole" })).toBeVisible();
});

test("suspendre puis reprendre un agent", async ({ page }) => {
  await page.goto("/#/agents");
  await page.getByRole("button", { name: "Suspendre principal" }).click();
  await expect(page.getByText("Suspension demandée.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Reprendre principal" })).toBeVisible();
  await page.getByRole("button", { name: "Reprendre principal" }).click();
  await expect(page.getByRole("button", { name: "Suspendre principal" })).toBeVisible();
});

test("enregistrer l'apparence applique la police dyslexie", async ({ page }) => {
  await page.goto("/#/apparence");
  await page.getByText("Dyslexie", { exact: true }).click();
  await expect(page.getByRole("radio", { name: /Dyslexie/ })).toBeChecked();
  await page.getByRole("button", { name: "Enregistrer l'apparence" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Apparence enregistrée" }).first()).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => getComputedStyle(document.body).fontFamily))
    .toContain("OpenDyslexic");
  // Remise à l'état initial pour les autres tests.
  await page.getByText("Police du thème", { exact: true }).click();
  await page.getByRole("button", { name: "Enregistrer l'apparence" }).click();
});

test("journal filtré sur les erreurs", async ({ page }) => {
  await page.goto("/#/journal");
  await page.getByRole("button", { name: /Statut/ }).click();
  await page.getByRole("option", { name: "Erreurs seulement" }).click();
  const lignes = page.getByRole("table").getByRole("row");
  await expect(lignes).toHaveCount(4); // en-tête + 3 erreurs (dont une boucle de démonstration)
  await expect(page.getByRole("table").getByText("Réussi")).toHaveCount(0);
});

test("barre latérale : conversations récentes, recherche et budget du mois (ADR 0064, 0078)", async ({ page }) => {
  await page.goto("/#/");
  const recentes = page.getByRole("navigation", { name: "Conversations récentes" });
  // Un lien de conversation (la liste se charge après « Toutes les conversations »).
  const premiere = recentes.getByRole("listitem").first().getByRole("link");
  await expect(premiere).toBeVisible();
  // Les propositions de la veille restent dans « Propositions », pas dans les conversations.
  await expect(recentes.getByRole("link", { name: /Ancienne idée/ })).toHaveCount(0);
  await expect(page.getByRole("meter", { name: "Ce mois" })).toBeVisible();
  await premiere.click();
  await expect(page.getByRole("list", { name: "Échanges" })).toBeVisible();
  await recentes.getByRole("searchbox", { name: "Rechercher dans les conversations" }).fill("factures");
  await recentes.getByRole("searchbox", { name: "Rechercher dans les conversations" }).press("Enter");
  await expect(page).toHaveTitle("Conversations : « factures » – Estran");
  await expect(page.getByRole("link", { name: "Trier les factures" })).toBeVisible();
});
