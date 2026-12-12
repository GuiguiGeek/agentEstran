// Dialogue vocal (ADR 0074) : dicter une demande (micro simulé, transcription simulée), la
// réponse s'affiche et peut être écoutée ; réglages de la voix dans Apparence, sans défaut axe.

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  // Micro simulé : une tonalité de 440 Hz, enregistrée par le vrai MediaRecorder.
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const contexte = new AudioContext();
      const oscillateur = contexte.createOscillator();
      const destination = contexte.createMediaStreamDestination();
      oscillateur.connect(destination);
      oscillateur.start();
      return destination.stream;
    };
  });
  await page.route("**/api/voix", (route) =>
    route.fulfill({
      json: {
        transcription_adresse: "http://127.0.0.1:8178/inference", transcription_format: "whisper.cpp",
        transcription_modele: "whisper-1", langue: "fr", lecture_auto: false, vitesse: 1, voix: null,
        transcription: true, aide: "",
      },
    }),
  );
});

test("dicter une demande, en mode conversation", async ({ page }) => {
  let wav = "";
  await page.route("**/api/voix/transcrire", async (route) => {
    const corps = route.request().postDataBuffer();
    wav = corps ? corps.subarray(0, 4).toString("latin1") + corps.subarray(8, 12).toString("latin1") : "";
    await route.fulfill({ json: { texte: "Que fait la revue quotidienne ?" } });
  });
  await page.goto("/#/");
  const zone = page.getByRole("form", { name: "Nouvelle demande" });
  const conversation = zone.getByRole("checkbox", { name: /Conversation vocale/ });
  await expect(conversation).toBeVisible();
  await zone.getByText(/^Conversation vocale/).click();
  await expect(conversation).toBeChecked();
  await zone.getByRole("button", { name: "Dicter" }).click();
  await expect(zone.getByRole("button", { name: "Terminer la dictée" })).toHaveAttribute("aria-pressed", "true");
  await page.waitForTimeout(500);
  await zone.getByRole("button", { name: "Terminer la dictée" }).click();
  {
    // Conversation vocale : la demande part seule et la réponse s'affiche dans le fil.
    await expect(page.getByText("La revue quotidienne relit le kanban chaque jour à 8 h.")).toBeVisible();
    await expect(page.getByRole("list", { name: "Échanges" }).getByText("Que fait la revue quotidienne ?")).toBeVisible();
  }
  expect(wav).toBe("RIFFWAVE");
});

test("réglages de la voix dans Apparence", async ({ page }) => {
  await page.unroute("**/api/voix");
  await page.goto("/#/apparence");
  const section = page.getByRole("region", { name: "Voix" });
  await expect(section.getByLabel("Serveur de transcription")).toBeVisible();
  const axe = await new AxeBuilder({ page }).include("#titre-voix").withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations).toEqual([]);
  await section.getByLabel("Serveur de transcription").fill("http://127.0.0.1:8178/inference");
  await page.getByRole("button", { name: "Enregistrer l'apparence" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Apparence enregistrée" })).toBeVisible();
  const reglages = await page.request.get("/api/voix");
  expect((await reglages.json()).transcription).toBe(true);
});
