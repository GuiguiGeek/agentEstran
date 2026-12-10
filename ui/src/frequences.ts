// Fréquences d'actualisation de l'interface (interface.yaml, section actualisation:, ADR 0053).
// Lues une fois au chargement ; la page Apparence les modifie et les republie ici.

import { useEffect, useState } from "react";
import { api } from "./api";
import type { Actualisation } from "./api";

export const FREQUENCES_DEFAUT: Actualisation = {
  flux_s: 1,
  tableau_de_bord_s: 15,
  agents_s: 15,
  machine_s: 15,
  planification_s: 60,
  observation_s: 30,
};

let courantes: Actualisation = FREQUENCES_DEFAUT;
let chargement: Promise<Actualisation> | null = null;
const abonnes = new Set<(f: Actualisation) => void>();

export function chargerFrequences(): Promise<Actualisation> {
  chargement ??= api
    .interface()
    .then((r) => {
      publierFrequences(r.config.actualisation ?? FREQUENCES_DEFAUT);
      return courantes;
    })
    .catch(() => courantes);
  return chargement;
}

export function publierFrequences(f: Actualisation): void {
  courantes = { ...FREQUENCES_DEFAUT, ...f };
  abonnes.forEach((x) => x(courantes));
}

/** Période d'actualisation d'une page, en millisecondes. */
export function useFrequence(cle: Exclude<keyof Actualisation, "flux_s">): number {
  const [f, setF] = useState(courantes);
  useEffect(() => {
    abonnes.add(setF);
    void chargerFrequences();
    return () => {
      abonnes.delete(setF);
    };
  }, []);
  return Math.max(2, f[cle]) * 1000;
}
