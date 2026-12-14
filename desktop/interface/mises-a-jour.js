// Mises à jour depuis l'interface, avec sauvegarde préalable et retour arrière (EF-INS-07).
import { $, annoncer, appeler, ecouter, texteErreur } from "./commun.js";

const etat = $("#etat");
const btnRechercher = $("#rechercher");
const boutons = ["#rechercher", "#installer", "#revenir", "#confirmer-retour"].map($);
let configure = false;

function occupe(oui) {
  for (const b of boutons) b.disabled = oui;
  btnRechercher.disabled = oui || !configure;
}

function dateLisible(secondes) {
  const n = Number(secondes);
  if (!n) return "";
  return new Date(n * 1000).toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" });
}

async function charger() {
  try {
    const infos = await appeler("infos_maj");
    configure = Boolean(infos.configure);
    $("#version").textContent = infos.version;
    if (!configure) {
      btnRechercher.disabled = true;
      annoncer(
        etat,
        "Cette version a été construite sans clé de signature : les mises à jour automatiques " +
          "sont désactivées. Installez les nouvelles versions à la main.",
      );
    }
    if (infos.retour) {
      const r = infos.retour;
      const quand = dateLisible(r.le);
      $("#texte-retour").textContent =
        `Estran a été mis à jour de la version ${r.de} vers la version ${r.vers}${quand ? ` le ${quand}` : ""}. ` +
        `Revenir réinstalle la version ${r.de} et remet vos données dans l'état du point ` +
        `de sauvegarde pris juste avant la mise à jour.`;
      $("#avertissement-retour").textContent =
        `Le travail fait par vos agents depuis la mise à jour sera mis de côté (l'état actuel ` +
        `est sauvegardé avant la restauration). Les actions déjà faites à l'extérieur ` +
        `(messages envoyés, fichiers modifiés) ne sont pas annulées.`;
      $("#retour").hidden = false;
    }
  } catch (e) {
    annoncer(etat, texteErreur(e), "erreur");
  }
}

$("#rechercher").addEventListener("click", async () => {
  occupe(true);
  annoncer(etat, "Recherche en cours…");
  try {
    const maj = await appeler("verifier_maj");
    if (!maj) {
      $("#disponible").hidden = true;
      annoncer(etat, "Estran est à jour.", "succes");
    } else {
      $("#titre-disponible").textContent = `Version ${maj.version} disponible`;
      $("#notes").textContent = maj.notes || "Aucune note de version.";
      $("#disponible").hidden = false;
      annoncer(etat, `La version ${maj.version} est disponible.`);
    }
  } catch (e) {
    annoncer(etat, texteErreur(e), "erreur");
  } finally {
    occupe(false);
  }
});

async function executer(commande) {
  occupe(true);
  $("#avancement").hidden = false;
  try {
    await appeler(commande);
  } catch (e) {
    $("#avancement").hidden = true;
    annoncer(etat, texteErreur(e), "erreur");
    occupe(false);
  }
}

$("#installer").addEventListener("click", () => executer("installer_maj"));

$("#revenir").addEventListener("click", () => {
  $("#confirmation").hidden = false;
  $("#avertissement-retour").focus();
});
$("#annuler-retour").addEventListener("click", () => {
  $("#confirmation").hidden = true;
  $("#revenir").focus();
});
$("#confirmer-retour").addEventListener("click", () => executer("revenir_version"));

ecouter("maj-etape", (texte) => {
  $("#etape").textContent = texte;
  annoncer(etat, texte);
});
ecouter("maj-progression", ({ recu, total }) => {
  const barre = $("#progression");
  if (total) {
    barre.value = Math.round((recu / total) * 100);
  } else {
    barre.removeAttribute("value");
  }
});

charger();
