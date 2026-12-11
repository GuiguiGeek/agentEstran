// Demande en langage courant (ADR 0059, 0061) : une zone de saisie ; Estran répond, propose
// un agent et une carte pré-remplie, ou des actions sur l'installation, exécutées seulement
// après validation. Au clavier, et sans défaut axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const REGLES = ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"];

test("demande depuis l'accueil : agent proposé, carte relue, envoi", async ({ page }) => {
  await page.goto("/#/");
  const zone = page.getByRole("form", { name: "Nouvelle demande" });
  await zone.getByLabel("Que voulez-vous confier à Estran ?").fill("Fais-moi un point sur les nouveautés de Tauri");
  await zone.getByRole("button", { name: "Envoyer la demande" }).click();

  await expect(page.getByRole("heading", { name: "Réponse d'Estran" })).toBeFocused();
  const confier = page.getByRole("form", { name: "Confier à un agent" });
  await expect(confier.getByLabel("Titre de la carte")).toHaveValue("Résumer les nouveautés de Tauri");
  await expect(confier.getByLabel("Projet")).toHaveValue("veille");
  await expect(confier.getByText("Proposé par le modèle de répartition : Demande générale.")).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations).toEqual([]);

  await confier.getByRole("button", { name: "Envoyer à principal" }).click();
  const confirmation = page.getByText(/Carte « Résumer les nouveautés de Tauri » envoyée à principal/);
  await expect(confirmation).toBeFocused();
  await page.getByRole("link", { name: "Voir le kanban de principal" }).click();
  await expect(page).toHaveTitle("Travaux de principal – Estran");
  await expect(page.getByRole("article", { name: "Résumer les nouveautés de Tauri" })).toBeVisible();
});

test("demande depuis l'en-tête, au clavier, puis modification", async ({ page }) => {
  await page.goto("/#/journal");
  await page.getByRole("button", { name: "Nouvelle demande" }).focus();
  await page.keyboard.press("Enter");
  const fenetre = page.getByRole("dialog", { name: "Nouvelle demande" });
  await expect(fenetre.getByLabel("Que voulez-vous confier à Estran ?")).toBeFocused();
  await page.keyboard.type("Vérifie les sauvegardes");
  await fenetre.getByRole("button", { name: "Envoyer la demande" }).focus();
  await page.keyboard.press("Enter");
  await expect(fenetre.getByRole("heading", { name: "Réponse d'Estran" })).toBeFocused();
  await expect(fenetre.getByText("Vérifie les sauvegardes")).toBeVisible();
  await fenetre.getByRole("button", { name: /Agent$/ }).click();
  await expect(page.getByRole("option").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await fenetre.getByRole("button", { name: "Modifier la demande" }).click();
  await expect(fenetre.getByLabel("Que voulez-vous confier à Estran ?")).toHaveValue("Vérifie les sauvegardes");
});

test("une question reçoit une réponse, sans action", async ({ page }) => {
  await page.goto("/#/");
  const zone = page.getByRole("form", { name: "Nouvelle demande" });
  await zone.getByLabel("Que voulez-vous confier à Estran ?").fill("Que fait la revue quotidienne ?");
  await zone.getByRole("button", { name: "Envoyer la demande" }).click();
  await expect(page.getByText("La revue quotidienne relit le kanban chaque jour à 8 h.")).toBeVisible();
  await expect(page.getByRole("form", { name: "Actions proposées" })).toHaveCount(0);
});

test("créer une tâche planifiée par une demande, après validation", async ({ page }) => {
  await page.goto("/#/");
  const zone = page.getByRole("form", { name: "Nouvelle demande" });
  await zone.getByLabel("Que voulez-vous confier à Estran ?").fill("Chaque lundi à 9 h, fais le point de la semaine");
  await zone.getByRole("button", { name: "Envoyer la demande" }).click();

  const actions = page.getByRole("form", { name: "Actions proposées" });
  const creer = actions.getByRole("checkbox", { name: /Créer la tâche planifiée « point-du-lundi »/ });
  await expect(creer).toBeChecked();
  const impossible = actions.getByRole("checkbox", { name: /Activer la tâche « inexistante »/ });
  await expect(impossible).toBeDisabled();
  await expect(actions.getByText(/Impossible : Tâche planifiée inconnue : inexistante/)).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations).toEqual([]);

  await actions.getByRole("button", { name: "Faire l'action cochée" }).click();
  await expect(page.getByRole("heading", { name: "Actions faites" })).toBeFocused();
  await expect(page.getByText("Fait : Tâche « point-du-lundi » créée.")).toBeVisible();

  await page.goto("/#/planification/point-du-lundi");
  await expect(page.getByRole("region", { name: "Ce que fait cette tâche" })).toContainText(
    "Faire le point de la semaine.",
  );
});
