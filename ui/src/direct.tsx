// Actualisation en direct (flux SSE /api/flux) et annonces pour les lecteurs d'écran.

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";
import type { Etat, Span } from "./api";
import { chargerFrequences } from "./frequences";

type Ecouteur = {
  journal?: (spans: Span[]) => void;
  kanban?: (agent: string) => void;
  alertes?: () => void;
};

type Direct = {
  etat: Etat | null;
  erreurEtat: string | null;
  connecte: boolean;
  /** Alertes ouvertes (EF-ALR-03), pour l'en-tête et le tableau de bord. */
  alertesOuvertes: number;
  ecouter: (ecouteur: Ecouteur) => () => void;
  annoncer: (message: string) => void;
};

const ContexteDirect = createContext<Direct | null>(null);

export function useDirect(): Direct {
  const direct = useContext(ContexteDirect);
  if (!direct) throw new Error("useDirect hors de FournisseurDirect");
  return direct;
}

export function FournisseurDirect({ children }: { children: ReactNode }) {
  const [etat, setEtat] = useState<Etat | null>(null);
  const [erreurEtat, setErreurEtat] = useState<string | null>(null);
  const [connecte, setConnecte] = useState(false);
  const [alertesOuvertes, setAlertesOuvertes] = useState(0);
  const [annonce, setAnnonce] = useState("");
  const ecouteurs = useRef(new Set<Ecouteur>());
  const enAttente = useRef<string[]>([]);
  const minuterie = useRef<number | undefined>(undefined);

  // ET-ACC-05 : les annonces sont regroupées (une toutes les 2 s au plus).
  const annoncer = useCallback((message: string) => {
    enAttente.current.push(message);
    if (minuterie.current !== undefined) return;
    minuterie.current = window.setTimeout(() => {
      setAnnonce(enAttente.current.join(" "));
      enAttente.current = [];
      minuterie.current = undefined;
    }, 2000);
  }, []);

  const ecouter = useCallback((ecouteur: Ecouteur) => {
    ecouteurs.current.add(ecouteur);
    return () => {
      ecouteurs.current.delete(ecouteur);
    };
  }, []);

  useEffect(() => {
    api
      .etat()
      .then(setEtat)
      .catch((e: Error) => setErreurEtat(e.message));
    api
      .alertes()
      .then((r) => setAlertesOuvertes(r.actives.length))
      .catch(() => undefined);
    let source: EventSource | null = null;
    let ferme = false;
    void chargerFrequences().then((f) => {
      if (ferme) return;
      source = ouvrirFlux(f.flux_s);
    });
    const ouvrirFlux = (intervalle: number): EventSource => {
      const source = new EventSource(`/api/flux?intervalle=${encodeURIComponent(intervalle)}`);
      source.onopen = () => setConnecte(true);
      source.onerror = () => setConnecte(false);
      source.addEventListener("etat", (e) => {
        setEtat(JSON.parse((e as MessageEvent<string>).data) as Etat);
        setErreurEtat(null);
      });
      source.addEventListener("journal", (e) => {
        const { spans } = JSON.parse((e as MessageEvent<string>).data) as { spans: Span[] };
        ecouteurs.current.forEach((x) => x.journal?.(spans));
      });
      source.addEventListener("kanban", (e) => {
        const { agent } = JSON.parse((e as MessageEvent<string>).data) as { agent: string };
        ecouteurs.current.forEach((x) => x.kanban?.(agent));
      });
      source.addEventListener("alertes", (e) => {
        const { actives } = JSON.parse((e as MessageEvent<string>).data) as { actives: number };
        setAlertesOuvertes(actives);
        ecouteurs.current.forEach((x) => x.alertes?.());
      });
      return source;
    };
    return () => {
      ferme = true;
      source?.close();
    };
  }, []);

  return (
    <ContexteDirect.Provider value={{ etat, erreurEtat, connecte, alertesOuvertes, ecouter, annoncer }}>
      {children}
      <div className="visuellement-cache" role="status" aria-live="polite" aria-atomic="true">
        {annonce}
      </div>
    </ContexteDirect.Provider>
  );
}
