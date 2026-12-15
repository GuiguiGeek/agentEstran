// Accueil conversationnel (ADR 0078, après 0059, 0073) : on écrit une demande, Estran répond
// dans un fil ; une demande confiée devient aussitôt une tâche suivie dans le fil, dont on peut
// changer l'agent tant qu'elle n'a pas commencé ; les actions sur l'installation attendent
// d'être cochées. Au clavier, et sans défaut axe-core.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const REGLES = ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"];

async function demander(page: Page, texte: string) {
  await page.goto("/#/");
  const zone = page.getByRole("form", { name: "Nouvelle demande" });
  await zone.getByRole("textbox", { name: "Nouvelle demande" }).fill(texte);
  await zone.getByRole("button", { name: "Envoyer" }).click();
  await expect(page).toHaveURL(/#\/conversation\//);
}

test("demande depuis l'accueil : tâche confiée, suivie dans le fil, agent modifiable", async ({ page }) => {
  await demander(page, "Fais-moi un point sur les nouveautés de Tauri");
  await expect(page.getByRole("heading", { level: 1, name: "Fais-moi un point sur les nouveautés de Tauri" })).toBeVisible();
  await expect(page).toHaveTitle("Fais-moi un point sur les nouveautés de Tauri – Estran");
  const fil = page.getByRole("list", { name: "Échanges" });
  await expect(fil.getByText("Fais-moi un point sur les nouveautés de Tauri", { exact: true })).toBeVisible();
  await expect(fil.getByText("Je confie cette demande à principal.")).toBeVisible();
  const suivi = fil.getByRole("region", { name: "Résumer les nouveautés de Tauri" });
  await expect(suivi.getByText("À faire")).toBeVisible();
  await expect(suivi.getByText("L'agent n'a pas encore commencé.")).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations).toEqual([]);

  // La conversation apparaît dans la barre latérale, page courante.
  const recentes = page.getByRole("navigation", { name: "Conversations récentes" });
  await expect(recentes.getByRole("link", { name: /Fais-moi un point sur les nouveautés de Tauri/ })).toHaveAttribute(
    "aria-current",
    "page",
  );

  // Changer d'agent avant le début : la tâche passe à « veilleur ».
  await fil.getByRole("button", { name: "Choisir un autre agent" }).click();
  const changer = page.getByRole("form", { name: "Choisir un autre agent" });
  await changer.getByRole("button", { name: /Agent$/ }).click();
  await page.getByRole("option", { name: "veilleur" }).click();
  await changer.getByRole("button", { name: "Confier à veilleur" }).click();
  await expect(fil.getByText("Confiée à veilleur, à votre demande.")).toBeVisible();
  await expect(fil.getByText("Remplace la tâche d'abord confiée à principal, annulée.")).toBeVisible();

  // La tâche est dans « Travaux en cours » ; son titre mène à sa conversation (ADR 0083).
  await page.goto("/#/kanban/veilleur");
  const carte = page.getByRole("article", { name: "Résumer les nouveautés de Tauri" });
  await carte.getByRole("link", { name: "Résumer les nouveautés de Tauri" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Fais-moi un point sur les nouveautés de Tauri" })).toBeVisible();
});

test("une question reçoit une réponse dans le fil, et la suite s'écrit en bas", async ({ page }) => {
  await demander(page, "Que fait la revue quotidienne ?");
  const fil = page.getByRole("list", { name: "Échanges" });
  await expect(fil.getByText("La revue quotidienne relit le kanban chaque jour à 8 h.")).toBeVisible();
  await expect(page.getByRole("form", { name: "Actions proposées" })).toHaveCount(0);

  // Suite au clavier : Ctrl+Entrée envoie.
  const reponse = page.getByRole("textbox", { name: "Répondre à Estran" });
  await reponse.fill("Et le dimanche ?");
  await reponse.press("Control+Enter");
  await expect(fil.getByText("Et le dimanche ?")).toBeVisible();
  await expect(fil.getByText("La revue quotidienne relit le kanban chaque jour à 8 h.")).toHaveCount(2);
});

test("créer une tâche planifiée par une demande, après validation", async ({ page }) => {
  await demander(page, "Chaque lundi à 9 h, fais le point de la semaine");
  const actions = page.getByRole("form", { name: "Actions proposées" });
  const creer = actions.getByRole("checkbox", { name: /Créer la tâche planifiée « point-du-lundi »/ });
  await expect(creer).toBeChecked();
  const impossible = actions.getByRole("checkbox", { name: /Activer la tâche « inexistante »/ });
  await expect(impossible).toBeDisabled();
  await expect(actions.getByText(/Impossible : Tâche planifiée inconnue : inexistante/)).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations).toEqual([]);

  await actions.getByRole("button", { name: "Faire l'action cochée" }).click();
  await expect(page.getByText("Fait : Tâche « point-du-lundi » créée.")).toBeVisible();
  await expect(page.getByRole("form", { name: "Actions proposées" })).toHaveCount(0);

  await page.goto("/#/planification/point-du-lundi");
  await expect(page.getByRole("region", { name: "Ce que fait cette tâche" })).toContainText(
    "Faire le point de la semaine.",
  );
});

test("une carte créée ailleurs a sa conversation : accord demandé et résultat dans le fil", async ({ page }) => {
  await page.goto("/#/");
  const recentes = page.getByRole("navigation", { name: "Conversations récentes" });
  await recentes.getByRole("link", { name: /Publier la version 0.7/ }).click();
  const fil = page.getByRole("list", { name: "Échanges" });
  await expect(fil.getByText("Tâche créée depuis les travaux de principal.")).toBeVisible();
  // L'accord demandé se donne dans le fil (un autre test a pu déjà accorder git_push).
  await expect(fil.getByRole("heading", { name: /principal demande votre accord : (git_push|achat)/ }).first()).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(REGLES).analyze();
  expect(axe.violations).toEqual([]);

  await page.goto("/#/conversations");
  await page.getByRole("searchbox", { name: /Rechercher \(titre/ }).fill("RAG");
  await page.getByRole("link", { name: "Mesurer la recherche RAG" }).click();
  const resultat = page.getByRole("region", { name: "Mesurer la recherche RAG" });
  await expect(resultat.getByText("Rappel à 10 mesuré : 0,86 (cible 0,82).")).toBeVisible();
  await expect(resultat.getByText("Terminé")).toBeVisible();
});
