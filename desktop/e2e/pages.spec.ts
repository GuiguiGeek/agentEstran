import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { simulerTauri } from "./simulation";

// Règles RGAA vérifiables automatiquement (WCAG 2.1 A et AA), comme l'interface web.
async function sansViolation(page: Page): Promise<void> {
  const resultat = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(resultat.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
}

async function sansDefilementHorizontal(page: Page): Promise<void> {
  const deborde = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(deborde).toBe(false);
}

const ERREUR = {
  statut: { etat: "erreur", message: "Le cœur d'Estran s'est arrêté 6 fois en 10 minutes." },
  resume: null,
  journal: "/home/exemple/.local/share/estran/journaux/superviseur.log",
  version_application: "0.2.0",
};

for (const schema of ["light", "dark"] as const) {
  test.describe(`schéma ${schema}`, () => {
    test.use({ colorScheme: schema });

    test("chargement : démarrage puis erreur avec relance (ET-PLT-02)", async ({ page }) => {
      await simulerTauri(page, {
        statut_coeur: { ...ERREUR, statut: { etat: "demarrage", message: "Démarrage du cœur…" } },
      });
      await page.goto("/chargement.html");
      await expect(page).toHaveTitle("Estran : démarrage");
      await expect(page.getByRole("status")).toHaveText("Démarrage du cœur…");
      await expect(page.getByRole("button", { name: "Relancer le cœur" })).toBeHidden();
      await sansViolation(page);

      await page.evaluate((e) => (window as unknown as { emettre: (n: string, c: unknown) => void }).emettre("statut-coeur", e), ERREUR);
      await expect(page.getByRole("status")).toContainText("6 fois en 10 minutes");
      const relancer = page.getByRole("button", { name: "Relancer le cœur" });
      await expect(relancer).toBeVisible();
      await sansViolation(page);
      await relancer.click();
      await expect(page.getByRole("status")).toHaveText("Relance demandée…");
    });

    test("mises à jour : version disponible et retour arrière confirmé (EF-INS-07)", async ({
      page,
    }) => {
      await simulerTauri(page, {
        infos_maj: {
          version: "0.3.0",
          configure: true,
          depot: "https://example.invalid",
          retour: { de: "0.2.0", vers: "0.3.0", point: "sauvegarde/x", le: "1765300000" },
        },
        verifier_maj: { version: "0.4.0", notes: "Corrections.", date: null },
        installer_maj: { erreur: "Point de sauvegarde non créé : la mise à jour n'a pas été installée." },
      });
      await page.goto("/mises-a-jour.html");
      await expect(page.locator("#version")).toHaveText("0.3.0");
      await expect(page.getByRole("heading", { name: "Revenir à la version précédente" })).toBeVisible();
      await sansViolation(page);

      await page.getByRole("button", { name: "Rechercher une mise à jour" }).click();
      await expect(page.getByRole("heading", { name: "Version 0.4.0 disponible" })).toBeVisible();
      await page.getByRole("button", { name: "Installer et redémarrer" }).click();
      await expect(page.getByRole("status")).toContainText("Point de sauvegarde non créé");
      await sansViolation(page);

      await page.getByRole("button", { name: "Revenir à la version précédente…" }).click();
      await expect(page.locator("#avertissement-retour")).toBeFocused();
      await expect(page.getByRole("button", { name: "Confirmer le retour" })).toBeVisible();
      await sansViolation(page);
      await page.getByRole("button", { name: "Annuler" }).click();
      await expect(page.getByRole("button", { name: "Confirmer le retour" })).toBeHidden();
    });

    test("mises à jour : construction sans clé, explication claire", async ({ page }) => {
      await simulerTauri(page, {
        infos_maj: { version: "0.1.0", configure: false, depot: "x", retour: null },
      });
      await page.goto("/mises-a-jour.html");
      await expect(page.getByRole("status")).toContainText("sans clé de signature");
      await expect(page.getByRole("button", { name: "Rechercher une mise à jour" })).toBeDisabled();
    });

    test("désinstallation : conserver ou exporter les données (EF-INS-08)", async ({ page }) => {
      await simulerTauri(page, {
        infos_desinstallation: {
          methode: "deb",
          donnees: "/home/exemple/.local/share/estran",
          configuration: "/home/exemple/.local/share/estran/config",
          commande: "sudo apt remove estran",
          paquet: "estran",
        },
        exporter_donnees: "/home/exemple/Bureau/estran-export-20261209.zip",
        lancer_desinstallation: { erreur: "Désinstallation refusée ou annulée." },
      });
      await page.goto("/desinstaller.html");
      await expect(page.locator("#donnees")).toHaveText("/home/exemple/.local/share/estran");
      await expect(page.getByRole("radio", { name: /conserver ici/ })).toBeChecked();
      await sansViolation(page);

      await page.getByRole("radio", { name: /exporter aussi/ }).check();
      await page.getByRole("button", { name: "Désinstaller Estran" }).click();
      await expect(page.getByRole("status")).toContainText("Choisissez d'abord le dossier");
      await expect(page.getByRole("button", { name: "Choisir le dossier de l'archive…" })).toBeFocused();

      await page.getByRole("button", { name: "Choisir le dossier de l'archive…" }).click();
      await expect(page.locator("#dossier-choisi")).toContainText("/home/exemple/Bureau");
      await page.getByRole("button", { name: "Désinstaller Estran" }).click();
      await expect(page.getByRole("status")).toContainText("Désinstallation refusée");
      await expect(page.locator("#commande")).toHaveText("sudo apt remove estran");
      const appels = await page.evaluate(() => (window as unknown as { appels: { commande: string }[] }).appels.map((a) => a.commande));
      expect(appels).toContain("exporter_donnees");
      await sansViolation(page);
    });
  });
}

test("les pages se lisent à 320 px sans défilement horizontal (RGAA 10.11)", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await simulerTauri(page, {
    statut_coeur: ERREUR,
    infos_maj: { version: "0.1.0", configure: true, depot: "x", retour: { de: "0.0.9", vers: "0.1.0", point: "p", le: "0" } },
    infos_desinstallation: { methode: "windows", donnees: "C:\\Users\\exemple\\AppData\\Local\\Estran\\donnees-tres-longues", configuration: null, commande: null, paquet: "estran" },
  });
  for (const chemin of ["/chargement.html", "/mises-a-jour.html", "/desinstaller.html"]) {
    await page.goto(chemin);
    await page.waitForLoadState("networkidle");
    await sansDefilementHorizontal(page);
  }
});
