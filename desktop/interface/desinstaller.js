// Désinstallation : conserver ou exporter les données (EF-INS-08).
import {
  $,
  annoncer,
  appeler,
  choisirDossier,
  fermerFenetre,
  texteErreur,
} from "./commun.js";

const etat = $("#etat");
let dossier = null;
let infos = null;

function exporter() {
  return document.querySelector('input[name="donnees"]:checked').value === "exporter";
}

for (const radio of document.querySelectorAll('input[name="donnees"]')) {
  radio.addEventListener("change", () => {
    $("#choix-export").hidden = !exporter();
  });
}

$("#choisir").addEventListener("click", async () => {
  try {
    const choisi = await choisirDossier("Dossier de l'archive d'export");
    if (choisi) {
      dossier = choisi;
      $("#dossier-choisi").textContent = `Archive écrite dans : ${choisi}`;
    }
  } catch (e) {
    annoncer(etat, texteErreur(e), "erreur");
  }
});

$("#annuler").addEventListener("click", fermerFenetre);

$("#formulaire").addEventListener("submit", async (evenement) => {
  evenement.preventDefault();
  const bouton = $("#desinstaller");
  if (exporter() && !dossier) {
    annoncer(etat, "Choisissez d'abord le dossier où écrire l'archive.", "erreur");
    $("#choisir").focus();
    return;
  }
  bouton.disabled = true;
  try {
    if (exporter()) {
      annoncer(etat, "Export des données en cours… Cela peut prendre quelques minutes.");
      const archive = await appeler("exporter_donnees", { dossier });
      annoncer(etat, `Données exportées dans ${archive}. Désinstallation…`, "succes");
    } else {
      annoncer(etat, "Arrêt d'Estran et désinstallation…");
    }
    await appeler("lancer_desinstallation");
  } catch (e) {
    annoncer(etat, texteErreur(e), "erreur");
    if (infos?.commande) {
      $("#commande").textContent = infos.commande;
      $("#manuel").hidden = false;
    }
    bouton.disabled = false;
  }
});

appeler("infos_desinstallation")
  .then((i) => {
    infos = i;
    if (i.donnees) {
      $("#donnees").textContent = i.donnees;
      $("#emplacement").hidden = false;
    }
    if (i.methode === "inconnue") {
      annoncer(
        etat,
        "Estran ne sait pas comment il a été installé ici : retirez-le avec l'outil qui a " +
          "servi à l'installer. Vous pouvez quand même exporter vos données avant.",
      );
    }
  })
  .catch((e) => annoncer(etat, texteErreur(e), "erreur"));
