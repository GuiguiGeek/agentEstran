import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { FournisseurDirect } from "./direct";
import { Portail } from "./Portail";
import { installerRapportErreurs } from "./rapportErreurs";
import "./styles.css";
import { rechargerTheme } from "./theme";

installerRapportErreurs();
rechargerTheme();

const racine = document.getElementById("racine");
if (!racine) throw new Error("Élément #racine absent");
createRoot(racine).render(
  <StrictMode>
    <Portail>
      <FournisseurDirect>
        <App />
      </FournisseurDirect>
    </Portail>
  </StrictMode>,
);
