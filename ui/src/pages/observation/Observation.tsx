// Observation détaillée (lot 5, ADR 0037) : une page, une sous-navigation entre les vues et
// les filtres communs (EF-TDB-03). Chargée à la demande avec ECharts.

import type { ReactNode } from "react";
import { BarreFiltres, FournisseurFiltres } from "./Filtres";
import { VueChronologie } from "./Chronologie";
import { VueComposants } from "./Composants";
import { VueTrace } from "./Trace";
import { TITRES_VUES } from "./titres";
import { VueContexte, VueFluxKanban, VueInterAgents, VueMemoire, VueRag, VueRoutage } from "./Vues";

const CONTENUS: Record<string, () => ReactNode> = {
  composants: () => <VueComposants />,
  chronologie: () => <VueChronologie />,
  contexte: () => <VueContexte />,
  routage: () => <VueRoutage />,
  memoire: () => <VueMemoire />,
  rag: () => <VueRag />,
  kanban: () => <VueFluxKanban />,
  "inter-agents": () => <VueInterAgents />,
};

export function PageObservation({ chemin }: { chemin: string }) {
  const [, , id = "composants", ...reste] = chemin.split("/");
  const contenu = CONTENUS[id];
  const trace = id === "trace" ? decodeURIComponent(reste.join("/")) : null;
  return (
    <FournisseurFiltres>
      <nav aria-label="Vues d'observation">
        <ul className="navigation sous-navigation">
          {TITRES_VUES.map((v) => (
            <li key={v.id}>
              <a href={`#/observation/${v.id}`} aria-current={v.id === id ? "page" : undefined}>
                {v.titre}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      {trace ? null : <BarreFiltres />}
      {trace ? <VueTrace id={trace} /> : contenu ? contenu() : <p>Cette vue n'existe pas.</p>}
    </FournisseurFiltres>
  );
}
