// Assistant de premier lancement (EF-INS-03 à 06, EF-THM-11, ADR 0043), sur une installation
// neuve servie par serveur_demo.py --assistant (fournisseurs et Telegram simulés).

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const port = Number(process.env.ESTRAN_E2E_PORT ?? 8799) + 2;
const base = `http://127.0.0.1:${port}`;
const MOT = "grande marée d'équinoxe";

async function accessible(page: Page) {
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.map((v) => `${v.id} : ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
}

async function etape(page: Page, titre: string) {
  const entete = page.getByRole("heading", { level: 1, name: titre });
  await expect(entete).toBeVisible();
  await expect(entete).toBeFocused();
}

test("EF-INS-03 premier lancement de bout en bout, au clavier et accessible", async ({ page }) => {
  await page.goto(`${base}/`);
  await expect(page.getByRole("heading", { level: 1, name: "Affichage et langue" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Étapes de la configuration" })).toBeVisible();
  await accessible(page);

  // EF-THM-11 : réglage d'adaptation appliqué dès le premier écran, avant tout mot de passe.
  await page.getByText("Dyslexie", { exact: true }).click();
  await expect
    .poll(async () => (await page.request.get(`${base}/api/interface`)).json())
    .toMatchObject({ config: { reglages: { police: "dyslexie" } } });
  await page.getByRole("button", { name: "Continuer" }).click();

  await etape(page, "Compte propriétaire");
  await expect(page.getByRole("button", { name: "Passer cette étape" })).toHaveCount(0);
  await page.getByLabel("Mot de passe").fill(MOT);
  await page.getByLabel("Confirmation").fill(MOT);
  await page.getByRole("button", { name: "Créer le compte" }).click();

  // ADR 0078 : emplacement des données, avant que quoi que ce soit ne s'y accumule.
  await etape(page, "Emplacement des données");
  await expect(page.getByRole("button", { name: "Ouvrir le dossier" })).toBeVisible();
  await accessible(page);
  await page.getByRole("button", { name: "Garder l'emplacement actuel" }).click();

  await expect(page.getByRole("heading", { level: 1, name: "Nouvelle installation ou restauration" })).toBeVisible();
  await accessible(page);
  await page.getByRole("button", { name: "Continuer" }).click();

  // EF-INS-05 : machine détectée, profil conseillé et limites expliquées.
  await etape(page, "Machine et profil");
  await expect(page.getByRole("heading", { name: "Profil conseillé : Raspberry Pi" })).toBeVisible();
  await expect(page.getByText(/Modèle de langage local : seuls de petits modèles/)).toBeVisible();
  await accessible(page);
  // Tient sur un écran étroit (320 px, RGAA 10.11).
  await page.setViewportSize({ width: 320, height: 700 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.getByRole("button", { name: "Continuer" }).click();

  // EF-INS-06 : clé refusée avec la marche à suivre, puis acceptée.
  await etape(page, "Modèles de langage");
  const anthropic = page.getByRole("region", { name: /Anthropic/ });
  await anthropic.getByLabel("Clé d'API Anthropic (Claude)").fill("sk-fausse");
  await anthropic.getByRole("button", { name: "Vérifier et enregistrer" }).click();
  await expect(anthropic.getByRole("status")).toContainText("refuse cette clé");
  await expect(anthropic.getByRole("status")).toContainText("Marche à suivre");
  await anthropic.getByLabel("Clé d'API Anthropic (Claude)").fill("sk-ant-demo-valide-0123456789");
  await anthropic.getByRole("button", { name: "Vérifier et enregistrer" }).click();
  await expect(anthropic.getByRole("status")).toContainText("Clé acceptée");
  await expect(page.getByText(/Modèles utilisables : claude-standard, claude-expert/)).toBeVisible();

  // ADR 0055 : modèle local proposé selon la machine (Pi de 8 Go : le plus petit), téléchargé
  // par Ollama puis inscrit au registre.
  const locaux = page.getByRole("region", { name: "Modèles locaux proposés pour cette machine" });
  await expect(locaux.getByText(/Ollama répond à/)).toBeVisible();
  const petit = locaux.getByRole("listitem", { name: /Qwen 3\.5 0,8 B/ });
  await expect(petit.getByText("Conseillé")).toBeVisible();
  await accessible(page);
  await petit.getByRole("button", { name: /Télécharger/ }).click();
  await expect(petit.getByText("Utilisable", { exact: true })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/Modèles utilisables : .*local-qwen3\.5-0\.8b-q8_0/)).toBeVisible();
  await accessible(page);
  await page.getByRole("button", { name: "Continuer" }).click();

  await etape(page, "Premier agent");
  await page.getByRole("button", { name: "Créer l'agent" }).click();

  await etape(page, "Telegram");
  await page.getByLabel("Jeton du bot").fill(`123456789:AAH${"d".repeat(32)}`);
  await page.getByRole("button", { name: "Vérifier le jeton" }).click();
  await expect(page.getByText("Bot reconnu : @estran_demo_bot.")).toBeVisible();
  await page.getByRole("button", { name: "Chercher mon identifiant" }).click();
  await expect(page.getByRole("radio", { name: /Camille/ })).toBeChecked();
  await accessible(page);
  await page.getByRole("button", { name: "Activer Telegram" }).click();

  // EF-INS-04 : une étape passée se reprend plus tard.
  await etape(page, "Première source de documents");
  await page.getByRole("button", { name: "Passer cette étape" }).click();

  await etape(page, "Récapitulatif");
  await expect(page.getByRole("button", { name: /Faire maintenant : Première source de documents/ })).toBeVisible();
  await accessible(page);
  await page.getByRole("button", { name: "Terminer et ouvrir Estran" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Accueil" })).toBeVisible();

  await page.goto(`${base}/#/configuration`);
  await expect(page.getByRole("row", { name: /Première source de documents Passée/ })).toBeVisible();
  await accessible(page);
});
