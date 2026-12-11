// Refonte des formulaires (ADR 0063) : liste + fiche, essentiel d'abord, réglages avancés
// repliés, horaire saisi en clair, étiquettes, libellés en français courant.

import { expect, test } from "@playwright/test";

test("Tâche planifiée : consignes visibles, horaire en clair, avancé replié", async ({ page }) => {
  await page.goto("/#/configuration/planification");
  await expect(page.getByRole("heading", { level: 1, name: "Configuration : Tâches planifiées" })).toBeVisible();
  // La liste résume chaque tâche en clair, la fiche de la première est ouverte.
  const element = page.getByRole("button", { name: /^revue-du-matin/ });
  await expect(element).toHaveAttribute("aria-current", "true");
  await expect(element).toContainText("Du lundi au vendredi à 8 h");
  // L'essentiel est visible sans rien déplier.
  await expect(page.getByRole("textbox", { name: "Consignes" })).toHaveValue(/sources suivies/);
  await expect(page.getByRole("textbox", { name: "Titre de la carte" })).toHaveValue("Revue du {date}");
  await expect(page.getByRole("radio", { name: "Normale" })).toBeChecked();
  await expect(page.getByText("Un résumé de dix lignes au plus")).toBeVisible();
  // Champs d'un autre type de déclencheur absents, réglages rares repliés, plus de « Clé : ».
  await expect(page.getByRole("group", { name: "Dossiers surveillés" })).toHaveCount(0);
  await expect(page.getByText("Si la précédente tourne encore")).toBeHidden();
  await expect(page.getByText(/Clé : /)).toHaveCount(0);

  // Horaire en clair : ajouter le samedi réécrit le cron et la phrase.
  await page.getByRole("button", { name: "samedi" }).click();
  await expect(page.getByText("Du lundi au samedi à 8 h (heure de Paris).")).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "Configuration valide, pas encore enregistrée." })).toBeVisible();
  await page.getByRole("button", { name: "Écrire une expression cron" }).click();
  await expect(page.getByRole("textbox", { name: "Horaire (expression cron)" })).toHaveValue("0 8 * * mon-sat");

  // Un critère s'ajoute en étiquette.
  await page.getByRole("textbox", { name: "Ajouter dans critères de réussite" }).fill("Sources citées");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Retirer « Sources citées »" })).toBeVisible();

  // Réglages avancés : dépliés à la demande, valeur par défaut en clair.
  await page.getByText("Réglages avancés").last().click();
  await expect(page.getByText("Si la précédente tourne encore")).toBeVisible();
});

test("Nouvelle tâche planifiée : ajoutée à la liste et ouverte", async ({ page }) => {
  await page.goto("/#/configuration/planification");
  await page.getByRole("textbox", { name: "Nom de la nouvelle tâche" }).fill("revue-du-soir");
  await page.getByRole("button", { name: "Nouvelle tâche planifiée" }).click();
  await expect(page.getByRole("button", { name: /^revue-du-soir/ })).toHaveAttribute("aria-current", "true");
  await expect(page.getByRole("heading", { level: 2, name: "revue-du-soir" })).toBeVisible();
  // Les champs obligatoires manquent : l'erreur est signalée sur l'élément de la liste.
  await expect(page.getByRole("button", { name: /^revue-du-soir/ })).toContainText("À corriger");
});

test("Registre de modèles : liste + fiche, capacités en boutons", async ({ page }) => {
  await page.goto("/#/configuration/modeles");
  await page.getByRole("button", { name: /claude-standard/ }).click();
  await expect(page.getByRole("heading", { level: 2, name: "claude-standard" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Modèle chez le fournisseur" })).toHaveValue("claude-sonnet-5-5");
  await expect(page.getByRole("button", { name: "Lire des images" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("group", { name: /Prix en \$ par million de tokens/ })).toBeVisible();
});

test("Nouvelle carte : essentiel d'abord, réglages avancés repliés", async ({ page }) => {
  await page.goto("/#/kanban");
  await page.getByRole("button", { name: "Nouvelle carte" }).click();
  const fenetre = page.getByRole("dialog", { name: "Nouvelle carte pour principal" });
  await expect(fenetre.getByRole("textbox", { name: "Titre" })).toBeFocused();
  await fenetre.getByRole("textbox", { name: "Titre" }).fill("Comparer les hébergeurs");
  await fenetre.getByRole("textbox", { name: "Consignes" }).fill("Trois offres gratuites.");
  await fenetre.getByRole("combobox", { name: "Projet" }).fill("site-perso");
  await page.keyboard.press("Tab"); // referme les propositions de projets
  await fenetre.getByRole("textbox", { name: "Ajouter dans critères de réussite" }).fill("Sources citées");
  await page.keyboard.press("Enter");
  await fenetre.getByText("Haute", { exact: true }).click();
  await expect(fenetre.getByRole("radio", { name: "Haute" })).toBeChecked();
  // Réglages avancés repliés, défauts en clair.
  await expect(fenetre.getByText("modèle choisi par le routeur, sans plafond propre, aucune validation")).toBeVisible();
  await expect(fenetre.getByRole("textbox", { name: "Budget de la carte" })).toBeHidden();
  await fenetre.getByText("Réglages avancés").click();
  await fenetre.getByRole("textbox", { name: "Ajouter dans sources à consulter" }).fill("https://exemple.org/offres");
  await page.keyboard.press("Enter");
  await fenetre.getByRole("button", { name: "Créer la carte" }).click();
  await expect(fenetre).toBeHidden();
  await expect(page.getByRole("article", { name: "Comparer les hébergeurs" })).toBeVisible();
});
