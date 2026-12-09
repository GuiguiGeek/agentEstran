// Accès aux commandes de l'application (API globale de Tauri, sans empaqueteur).
// Les pages ne contiennent aucun script en ligne : la politique de sécurité l'interdit.

const tauri = window.__TAURI__;

export function appeler(commande, arguments_ = {}) {
  if (!tauri) {
    return Promise.reject(new Error("Page ouverte hors de l'application Estran."));
  }
  return tauri.core.invoke(commande, arguments_);
}

export function ecouter(evenement, rappel) {
  if (!tauri) {
    return Promise.resolve(() => {});
  }
  return tauri.event.listen(evenement, (e) => rappel(e.payload));
}

export async function choisirDossier(titre) {
  if (tauri?.dialog?.open) {
    return tauri.dialog.open({ directory: true, multiple: false, title: titre });
  }
  return appeler("plugin:dialog|open", {
    options: { directory: true, multiple: false, title: titre },
  });
}

export function fermerFenetre() {
  tauri?.window?.getCurrentWindow?.().close();
}

/** Texte d'une erreur de commande (chaîne côté Rust, ou Error côté navigateur). */
export function texteErreur(erreur) {
  return typeof erreur === "string" ? erreur : erreur?.message ?? String(erreur);
}

/** Annonce dans une région vivante : vider puis remplir pour que la répétition soit lue. */
export function annoncer(element, texte, classe = "") {
  element.textContent = "";
  element.className = `message ${classe}`.trim();
  window.setTimeout(() => {
    element.textContent = texte;
  }, 50);
}

export const $ = (selecteur) => document.querySelector(selecteur);
