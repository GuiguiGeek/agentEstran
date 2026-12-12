// Titre de page fourni par la page elle-même, une fois ses données lues (titre d'une
// conversation, ADR 0078) : il devient le titre du document et le h1 (RGAA 8.6).

import { createContext, useContext, useEffect } from "react";

export const TitreDynamique = createContext<(titre: string | null) => void>(() => undefined);

export function useTitrePage(titre: string | null | undefined): void {
  const definir = useContext(TitreDynamique);
  useEffect(() => {
    definir(titre ?? null);
    return () => definir(null);
  }, [titre, definir]);
}
