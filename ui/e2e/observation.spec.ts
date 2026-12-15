// Lot 5, partie 2 (ADR 0037) : vues détaillées, filtres communs, trace au clic, reçus.
// EF-VIS-01 à 04, 06 à 10, EF-TDB-03, EF-TDB-04, EF-TDB-06, ET-UI-03, ET-UI-04, EF-ACC-07.

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

async function ouvrir(page: Page, vue: string, titre: string) {
  await page.goto(`/#/observation/${vue}`);
  await expect(page.getByRole("heading", { level: 1, name: `Observation : ${titre}` })).toBeVisible();
  await expect(page.getByText(/^Chargement/)).toHaveCount(0);
}

test.beforeEach(async ({ page }) => {
  // Filtres gardés pour la session : chaque test part d'une journée entière, sans filtre.
  await page.addInitScript(() => sessionStorage.setItem("estran:filtres-vues", JSON.stringify({ minutes: 1440 })));
});

test("EF-VIS-01 ET-UI-03 carte des composants : nœuds focusables avec leur état en texte", async ({ page }) => {
  await ouvrir(page, "composants", "Carte des composants");
  const graphe = page.getByRole("group", { name: "Modules de principal et appels entre eux" });
  const boucle = graphe.getByRole("link", { name: /Module boucle : (actif|inactif|en erreur), \d+ opérations/ });
  await expect(boucle).toBeVisible();
  await expect(graphe.getByRole("link", { name: /Module outils : .*dont \d+ en erreur/ })).toBeVisible();
  await page.getByText("Liste des liens", { exact: false }).first().click();
  await expect(page.getByText(/boucle appelle modeles : \d+ fois/).first()).toBeVisible();
  // Le nœud mène à la chronologie filtrée sur son module.
  await boucle.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Observation : Chronologie" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Module" })).toHaveValue("boucle");
  await expect(page.getByRole("cell", { name: "modeles.appel" })).toHaveCount(0);
});

test("EF-ACC-07 l'animation du flux se met en pause", async ({ page }) => {
  await ouvrir(page, "composants", "Carte des composants");
  const pause = page.getByRole("button", { name: "Mettre l'animation en pause" }).first();
  await pause.click();
  await expect(page.getByRole("button", { name: "Reprendre l'animation" }).first()).toBeVisible();
});

test("EF-VIS-02 EF-TDB-04 chronologie : liste au clavier, trace ouverte en cascade", async ({ page }) => {
  await page.addInitScript(() =>
    sessionStorage.setItem("estran:filtres-vues", JSON.stringify({ minutes: 1440, carte: "CARTE-B" })),
  );
  await ouvrir(page, "chronologie", "Chronologie");
  await expect(page.getByRole("status").filter({ hasText: /opérations sur la période/ })).toBeVisible();
  await expect(page.locator("canvas")).toHaveAttribute("aria-hidden", "true");
  const liste = page.getByRole("region", { name: /Opérations, de la plus récente/ });
  const lien = liste.getByRole("link", { name: "Ouvrir la trace de boucle.executer" }).first();
  await lien.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Observation : Détail d'une boucle" })).toBeVisible();
  // Cascade : arbre de <details> dépliables, attributs visibles.
  const racine = page.locator("details").first();
  await expect(racine.locator("summary").first()).toContainText("boucle.executer");
  await expect(page.getByText("statut_boucle")).toBeVisible();
  await expect(page.locator("summary", { hasText: "modeles.appel" }).first()).toBeVisible();
});

test("EF-TDB-03 filtres communs gardés d'une vue à l'autre", async ({ page }) => {
  await ouvrir(page, "chronologie", "Chronologie");
  await page.getByRole("textbox", { name: "Carte" }).fill("CARTE-B");
  await page.getByRole("button", { name: "Appliquer" }).click();
  await expect(page.getByRole("status").filter({ hasText: /^\d+ opérations/ })).toBeVisible();
  await page.getByRole("link", { name: "Routage", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Observation : Routage" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Carte" })).toHaveValue("CARTE-B");
  await expect(page.getByText("1 boucles routées, 0 escalades.")).toBeVisible();
  await page.getByRole("button", { name: "Effacer les filtres" }).click();
  await expect(page.getByText("3 boucles routées, 1 escalades.")).toBeVisible();
});

test("EF-VIS-04 06 08 contexte, routage et RAG", async ({ page }) => {
  await ouvrir(page, "contexte", "Contexte");
  await expect(page.getByRole("img", { name: /Taille du contexte.*seuil de compaction 60/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Compactions (3)" })).toBeVisible();
  await ouvrir(page, "routage", "Routage");
  await expect(page.getByText("De leger vers standard : 1 carte")).toBeVisible();
  await expect(page.getByRole("img", { name: /leger : 2 boucles, 50 % réussies/ })).toBeVisible();
  await ouvrir(page, "rag", "RAG");
  await expect(page.getByRole("img", { name: /Latence des recherches/ })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "depot-estran" })).toBeVisible();
});

test("EF-VIS-07 09 10 mémoire, flux du kanban et inter-agents", async ({ page }) => {
  await ouvrir(page, "memoire", "Mémoire");
  await expect(page.getByRole("heading", { name: "File de validation (1)" })).toBeVisible();
  await expect(page.getByText("Les tests tournent sous Linux seul.", { exact: false })).toBeVisible();
  await ouvrir(page, "kanban", "Flux du kanban");
  await expect(page.getByRole("img", { name: /Flux cumulé : cartes/ })).toBeVisible();
  await expect(page.getByRole("img", { name: /Flux cumulé par état/ })).toBeVisible();
  await ouvrir(page, "inter-agents", "Inter-agents");
  await expect(page.getByRole("img", { name: /Agent principal : 2 messages envoyés/ })).toBeVisible();
  await expect(page.getByText(/Nouvelle version de SQLite publiée/)).toBeVisible();
});

test("EF-TDB-06 une carte terminée affiche son détail complet", async ({ page }) => {
  await page.goto("/#/kanban");
  await expect(page.getByRole("heading", { level: 1, name: "Travaux en cours" })).toBeVisible();
  // Les tâches finies sont masquées par défaut (ADR 0078) : leur résultat est dans la conversation.
  await expect(page.getByRole("article", { name: "Mesurer la recherche RAG" })).toHaveCount(0);
  await page.getByText("Afficher aussi les tâches terminées et annulées").click();
  await expect(
    page.getByRole("article", { name: "Mesurer la recherche RAG" }).getByText("Résultat livré"),
  ).toBeVisible();
  await page.getByRole("button", { name: "Actions de « Mesurer la recherche RAG »" }).click();
  await page.getByRole("menuitem", { name: "Voir le détail" }).click();
  const fenetre = page.getByRole("dialog", { name: "Détail de « Mesurer la recherche RAG »" });
  // ADR 0057 et 0060 : résultat, tentatives et validations, tours, fichiers, notifications, approbations.
  await expect(fenetre.getByText("Rappel à 10 mesuré : 0,86 (cible 0,82).")).toBeVisible();
  await fenetre.getByRole("tab", { name: /Tentatives et validations/ }).click();
  await expect(fenetre.getByText("claude-standard")).toBeVisible();
  await expect(fenetre.getByText("Garder le plein texte flou pour les noms propres.")).toBeVisible();
  await expect(fenetre.getByText("docs/recette/lot-1.md", { exact: true })).toBeVisible();
  await fenetre.getByText("Historique des tours (2)").click();
  await expect(fenetre.getByText("Rappel à 10 : 0,82 attendu.")).toBeVisible();
  await fenetre.getByRole("tab", { name: "Fichiers (3)" }).click();
  await fenetre.getByRole("button", { name: "mesure-rag.md : aperçu" }).click();
  await expect(fenetre.getByText("Rappel à 10 : 0,86.")).toBeVisible();
  await fenetre.getByRole("tab", { name: "Notifications (1)" }).click();
  await expect(fenetre.getByText("Mesure du RAG en cours : index chargé.")).toBeVisible();
  await fenetre.getByRole("tab", { name: "Approbations (1)" }).click();
  await expect(fenetre.getByText("Écriture dans le dépôt.")).toBeVisible();
  await expect(fenetre.getByText(/Approuvée/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(fenetre).toHaveCount(0);
});

test("fichiers produits : aperçu, ouverture, dossier, téléchargement (ADR 0084)", async ({ page }) => {
  const ouvertures: unknown[] = [];
  // L'ouverture lancerait l'application de la machine de test : la réponse est simulée.
  await page.route("**/fichier/ouvrir", async (route) => {
    ouvertures.push(route.request().postDataJSON());
    await route.fulfill({ json: { ouvert: "x", mode: "application" } });
  });
  await page.goto("/#/kanban");
  await page.getByText("Afficher aussi les tâches terminées et annulées").click();
  await page.getByRole("button", { name: "Actions de « Mesurer la recherche RAG »" }).click();
  await page.getByRole("menuitem", { name: "Voir le détail" }).click();
  const fenetre = page.getByRole("dialog", { name: "Détail de « Mesurer la recherche RAG »" });
  await fenetre.getByRole("tab", { name: "Fichiers (3)" }).click();
  // Un CSV s'affiche en tableau.
  await fenetre.getByRole("button", { name: "rappel.csv : aperçu" }).click();
  const tableau = fenetre.getByRole("table");
  await expect(tableau.getByRole("columnheader", { name: "rappel" })).toBeVisible();
  await expect(tableau.getByRole("cell", { name: "0,86" })).toBeVisible();
  await expect(fenetre.getByText("mesures · écrit", { exact: false })).toBeVisible();
  // Téléchargement : le fichier lui-même, en pièce jointe.
  const lien = fenetre.getByRole("link", { name: "Télécharger mesure-rag.md" });
  const reponse = await page.request.get((await lien.getAttribute("href"))!);
  expect(reponse.headers()["content-disposition"]).toContain("attachment");
  expect(await reponse.text()).toContain("Rappel à 10 : 0,86.");
  // Ouvrir et montrer dans le dossier.
  await fenetre.getByRole("button", { name: /^Ouvrir avec l'application : mesure-rag\.md/ }).click();
  await fenetre.getByRole("button", { name: "Afficher mesure-rag.md dans son dossier" }).click();
  await expect.poll(() => ouvertures.length).toBe(2);
  expect(ouvertures).toEqual([
    { chemin: "mesure-rag.md", mode: "application" },
    { chemin: "mesure-rag.md", mode: "dossier" },
  ]);
  // Un programme écrit par un agent demande confirmation ; « Ne pas lancer » n'ouvre rien.
  await fenetre.getByRole("button", { name: /^Ouvrir avec l'application : relancer\.sh/ }).click();
  const alerte = page.getByRole("alertdialog", { name: "Lancer le programme « relancer.sh » ?" });
  await expect(alerte.getByRole("button", { name: "Ne pas lancer" })).toBeFocused();
  await alerte.getByRole("button", { name: "Ne pas lancer" }).click();
  expect(ouvertures).toHaveLength(2);
  await fenetre.getByRole("button", { name: /^Ouvrir avec l'application : relancer\.sh/ }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Lancer le programme" }).click();
  await expect.poll(() => ouvertures.length).toBe(3);
});
