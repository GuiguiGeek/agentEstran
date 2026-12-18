import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { LimiteErreur } from "./composants/LimiteErreur";
import { signalerErreurInterface } from "./api";
import { FournisseurDirect } from "./direct";
import { Portail } from "./Portail";
import "./styles.css";
import { rechargerTheme } from "./theme";

rechargerTheme();

// Erreurs hors rendu (promesses oubliées, gestionnaires d'événements) : au journal du cœur.
window.addEventListener("error", (e) =>
  signalerErreurInterface({ message: String(e.message), page: window.location.hash || "#/", pile: e.error?.stack }),
);
window.addEventListener("unhandledrejection", (e) => {
  const raison = e.reason as Error | undefined;
  signalerErreurInterface({
    message: raison?.message ? `${raison.name}: ${raison.message}` : String(e.reason),
    page: window.location.hash || "#/",
    pile: raison?.stack,
  });
});

const racine = document.getElementById("racine");
if (!racine) throw new Error("Élément #racine absent");
createRoot(racine).render(
  <StrictMode>
    <LimiteErreur>
      <Portail>
        <FournisseurDirect>
          <App />
        </FournisseurDirect>
      </Portail>
    </LimiteErreur>
  </StrictMode>,
);

// Application installable (ADR 0097) : le service worker ne garde que la page hors ligne.
// Pas dans l'application de bureau (Tauri), qui n'en a pas besoin.
if ("serviceWorker" in navigator && window.isSecureContext && !("__TAURI_INTERNALS__" in window)) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => undefined);
  });
}
