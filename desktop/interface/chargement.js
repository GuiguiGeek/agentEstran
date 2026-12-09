// Page affichée tant que le cœur n'est pas prêt (ET-PLT-02) : état clair, relance possible.
import { $, annoncer, appeler, ecouter, texteErreur } from "./commun.js";

const message = $("#message");
const detail = $("#detail");
const actions = $("#actions");
const activite = $("#activite");
let dernier = "";

function afficher(instantane) {
  const s = instantane.statut;
  let texte;
  let explication = "";
  let enErreur = false;
  switch (s.etat) {
    case "demarrage":
      texte = s.message || "Démarrage du cœur d'Estran…";
      explication = "Le premier démarrage peut prendre jusqu'à une minute.";
      break;
    case "pret":
      texte = "Le cœur est prêt : ouverture de l'interface…";
      break;
    case "injoignable":
      texte = `Le cœur ne répond plus depuis ${s.depuis_s} secondes.`;
      explication = "Estran attend encore un peu avant de le relancer automatiquement.";
      break;
    case "redemarrage":
      texte = `Le cœur s'est arrêté : ${s.raison}. Nouvelle tentative dans ${s.dans_s} secondes.`;
      explication = `Tentative ${s.tentative}. Si cela se répète, consultez le journal.`;
      break;
    case "erreur":
      texte = s.message;
      explication = "Corrigez la cause indiquée, puis relancez le cœur.";
      enErreur = true;
      break;
    default:
      texte = "Le cœur est arrêté.";
  }
  if (texte !== dernier) {
    annoncer(message, texte, enErreur ? "erreur" : "");
    dernier = texte;
  }
  detail.textContent = explication;
  actions.hidden = !(enErreur || s.etat === "redemarrage" || s.etat === "injoignable");
  activite.hidden = enErreur;
  if (instantane.version_application) {
    $("#version").textContent = `Application de bureau ${instantane.version_application}`;
  }
}

$("#relancer").addEventListener("click", async () => {
  try {
    await appeler("relancer_coeur");
    annoncer(message, "Relance demandée…");
  } catch (e) {
    annoncer(message, texteErreur(e), "erreur");
  }
});

$("#journal").addEventListener("click", () => {
  appeler("ouvrir_journal").catch((e) => annoncer(message, texteErreur(e), "erreur"));
});

ecouter("statut-coeur", afficher);
appeler("statut_coeur")
  .then(afficher)
  .catch((e) => annoncer(message, texteErreur(e), "erreur"));
