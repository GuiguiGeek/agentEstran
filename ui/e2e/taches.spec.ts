// Tâches planifiées en clair (ADR 0060) : la fiche dit d'abord ce que la tâche fera, une tâche
// se crée, se modifie, se désactive et se supprime depuis l'interface. Sans défaut axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const REGLES = ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"];

test("la fiche montre en clair ce que fait la tâche", async ({ page }) => {
  await page.goto("/#/planification/revue-quotidienne");
  const fiche = page.getByRole("region", { name: "Ce que fait cette tâche" });
  await expect(fiche).toContainText("« Revue du {date} »");
  await expect(fiche).toContainText("Relire le kanban et signaler les cartes bloquées.");
  await expect(fiche).toContainText("Liste des cartes bloquées");
  await expect(fiche).toContainText("principal · projet Estran");
  await expect(fiche).toContainText("4 heures");
  await expect(fiche).toContainText("Tous les jours à 8 h (heure de Paris)");
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations).toEqual([]);
});

test("créer, modifier, désactiver puis supprimer une tâche", async ({ page }) => {
  await page.goto("/#/planification");
  await page.getByRole("link", { name: "Nouvelle tâche planifiée" }).click();
  await expect(page).toHaveTitle("Nouvelle tâche planifiée – Estran");
  const formulaire = page.getByRole("form", { name: "Nouvelle tâche planifiée" });
  // Comme pour toute page, le focus va au titre (RGAA 12.6).
  await expect(page.getByRole("heading", { level: 1, name: "Nouvelle tâche planifiée" })).toBeFocused();
  await formulaire.getByLabel("Nom de la tâche").fill("bilan-du-soir");
  await formulaire.getByLabel("Titre de la carte").fill("Bilan du {date}");
  await formulaire.getByLabel("Consignes").fill("Résumer ce qui a été fait dans la journée.");
  await formulaire.getByLabel("Projet").fill("suivi");
  await formulaire.getByRole("button", { name: "Samedi" }).click();
  await formulaire.getByRole("button", { name: "Dimanche" }).click();
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations).toEqual([]);
  await formulaire.getByRole("button", { name: "Créer la tâche" }).click();

  await expect(page).toHaveTitle("Tâche planifiée : bilan-du-soir – Estran");
  const fiche = page.getByRole("region", { name: "Ce que fait cette tâche" });
  await expect(fiche).toContainText("Résumer ce qui a été fait dans la journée.");
  await expect(fiche).toContainText("Tous les jours à 8 h");

  await page.getByRole("button", { name: "Modifier" }).click();
  await page.getByLabel("Consignes").fill("Résumer la journée en cinq lignes.");
  await page.getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Tâche enregistrée." })).toBeVisible();
  await expect(fiche).toContainText("Résumer la journée en cinq lignes.");

  await page.getByRole("button", { name: "Désactiver" }).click();
  await expect(page.getByRole("status").filter({ hasText: "désactivée" })).toBeVisible();
  await expect(fiche).toContainText("Jamais : tâche désactivée");

  await page.getByRole("button", { name: "Supprimer" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Supprimer" }).click();
  await expect(page).toHaveTitle("Tâches planifiées – Estran");
  await expect(page.getByRole("link", { name: "bilan-du-soir" })).toHaveCount(0);
});

test("une saisie refusée est expliquée", async ({ page }) => {
  await page.goto("/#/planification/nouvelle");
  const formulaire = page.getByRole("form", { name: "Nouvelle tâche planifiée" });
  await formulaire.getByLabel("Nom de la tâche").fill("Nom Invalide");
  await formulaire.getByLabel("Titre de la carte").fill("Essai");
  await formulaire.getByLabel("Projet").fill("essai");
  await formulaire.getByRole("button", { name: "Créer la tâche" }).click();
  await expect(page.getByText(/minuscules, chiffres/)).toBeVisible();
});
