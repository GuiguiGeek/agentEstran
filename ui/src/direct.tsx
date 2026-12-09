// Actualisation en direct (flux SSE /api/flux) et annonces pour les lecteurs d'écran.

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";
import type { Etat, Span } from "./api";

type Ecouteur = { journal?: (spans: Span[]) => void; kanban?: (agent: string) => void };

type Direct = {
  etat: Etat | null;
  erreurEtat: string | null;
  connecte: boolean;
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
    const source = new EventSource("/api/flux");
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
    return () => source.close();
  }, []);

  return (
    <ContexteDirect.Provider value={{ etat, erreurEtat, connecte, ecouter, annoncer }}>
      {children}
      <div className="visuellement-cache" role="status" aria-live="polite" aria-atomic="true">
        {annonce}
      </div>
    </ContexteDirect.Provider>
  );
}
