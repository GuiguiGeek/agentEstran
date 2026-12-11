// Barre latérale (ADR 0064) : les dernières demandes, pour y revenir en un clic, et la
// dépense du mois face au plafond de budgets.yaml. Relue à chaque changement du kanban.

import { useCallback, useEffect, useState } from "react";
import { api, montant } from "../api";
import type { Menu } from "../api";
import { useDirect } from "../direct";
import { Jauge } from "./Jauges";

export function useMenu(): Menu | null {
  const { ecouter } = useDirect();
  const [menu, setMenu] = useState<Menu | null>(null);
  const lire = useCallback(() => {
    api
      .menu()
      .then(setMenu)
      .catch(() => setMenu(null));
  }, []);
  useEffect(() => {
    lire();
    const minuterie = window.setInterval(lire, 60_000);
    return () => window.clearInterval(minuterie);
  }, [lire]);
  useEffect(() => ecouter({ kanban: lire }), [ecouter, lire]);
  return menu;
}

/** Liste « Récents » : chaque demande ouvre les travaux de son agent. */
export function Recents({ menu }: { menu: Menu | null }) {
  if (!menu?.recents.length) return null;
  return (
    <nav className="recents" aria-labelledby="nav-recents">
      <p className="groupe-navigation" id="nav-recents">
        Récents
      </p>
      <ul>
        {menu.recents.map((r) => (
          <li key={`${r.agent}-${r.id}`}>
            <a href={`#/kanban/${encodeURIComponent(r.agent)}`} title={r.titre}>
              {r.titre}
              <span className="visuellement-cache"> ({r.agent})</span>
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Dépense du mois, face au plafond mensuel de toute l'installation. */
export function BudgetMois({ menu }: { menu: Menu | null }) {
  const budget = menu?.budget_mois;
  if (!budget) return null;
  return (
    <div className="budget-mois petit">
      <Jauge
        libelle="Ce mois"
        valeur={Math.min(budget.consomme, budget.limite)}
        max={budget.limite}
        haut={budget.limite * 0.8}
        texte={`${montant(budget.consomme)} $ sur ${montant(budget.limite)} $`}
      />
    </div>
  );
}
