// Filtres communs à toutes les vues d'observation (EF-TDB-03) : agent, projet, carte, module,
// période. Gardés pour la session de l'onglet, pour passer d'une vue à l'autre sans les perdre.

import { createContext, useContext, useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Button } from "react-aria-components";
import type { FiltresVue } from "../../api";
import { ChampTexte, Liste } from "../../composants/Champs";
import { useDirect } from "../../direct";
import { useFrequence } from "../../frequences";

export const PERIODES = [
  { id: "15", libelle: "15 dernières minutes" },
  { id: "60", libelle: "Dernière heure" },
  { id: "360", libelle: "6 dernières heures" },
  { id: "1440", libelle: "24 dernières heures" },
  { id: "10080", libelle: "7 derniers jours" },
  { id: "43200", libelle: "30 derniers jours" },
];

const CLE = "estran:filtres-vues";
const DEFAUT: FiltresVue = { minutes: 60 };

type Contexte = { filtres: FiltresVue; changer: (f: FiltresVue) => void };
const ContexteFiltres = createContext<Contexte | null>(null);

function lus(): FiltresVue {
  try {
    const brut = window.sessionStorage.getItem(CLE);
    return brut ? { ...DEFAUT, ...(JSON.parse(brut) as FiltresVue) } : DEFAUT;
  } catch {
    return DEFAUT;
  }
}

export function FournisseurFiltres({ children }: { children: ReactNode }) {
  const [filtres, setFiltres] = useState<FiltresVue>(lus);
  useEffect(() => {
    try {
      window.sessionStorage.setItem(CLE, JSON.stringify(filtres));
    } catch {
      // stockage indisponible (navigation privée) : filtres non gardés
    }
  }, [filtres]);
  return <ContexteFiltres.Provider value={{ filtres, changer: setFiltres }}>{children}</ContexteFiltres.Provider>;
}

export function useFiltres(): Contexte {
  const c = useContext(ContexteFiltres);
  if (!c) throw new Error("useFiltres hors de FournisseurFiltres");
  return c;
}

/** Charge une vue et la recharge quand les filtres changent, puis toutes les 15 s. */
export function useVue<T>(charger: (f: FiltresVue) => Promise<T>): { donnees: T | null; erreur: string | null } {
  const { filtres } = useFiltres();
  const [donnees, setDonnees] = useState<T | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const periode = useFrequence("observation_s");
  useEffect(() => {
    let actif = true;
    const lire = () =>
      charger(filtres)
        .then((r) => {
          if (!actif) return;
          setDonnees(r);
          setErreur(null);
        })
        .catch((e: Error) => actif && setErreur(e.message));
    void lire();
    const minuterie = window.setInterval(() => void lire(), periode);
    return () => {
      actif = false;
      window.clearInterval(minuterie);
    };
  }, [charger, filtres, periode]);
  return { donnees, erreur };
}

export function BarreFiltres() {
  const { filtres, changer } = useFiltres();
  const { etat } = useDirect();
  const [brouillon, setBrouillon] = useState(filtres);
  useEffect(() => setBrouillon(filtres), [filtres]);
  const agents = [
    { id: "", libelle: "Tous les agents" },
    ...(etat?.agents ?? []).map((a) => ({ id: a.nom, libelle: a.nom })),
  ];
  const appliquer = (e: FormEvent) => {
    e.preventDefault();
    changer({
      minutes: brouillon.minutes,
      agent: brouillon.agent || undefined,
      projet: brouillon.projet?.trim() || undefined,
      carte: brouillon.carte?.trim() || undefined,
      module: brouillon.module?.trim() || undefined,
    });
  };
  const actifs = (["agent", "projet", "carte", "module"] as const).filter((c) => filtres[c]);
  return (
    <form className="barre-outils filtres" onSubmit={appliquer} aria-label="Filtres des vues">
      <Liste
        label="Période"
        options={PERIODES}
        valeur={String(brouillon.minutes)}
        onChange={(v) => changer({ ...filtres, minutes: Number(v) })}
      />
      <Liste
        label="Agent"
        options={agents}
        valeur={brouillon.agent ?? ""}
        onChange={(v) => changer({ ...filtres, agent: v || undefined })}
      />
      <ChampTexte label="Projet" valeur={brouillon.projet ?? ""} onChange={(v) => setBrouillon({ ...brouillon, projet: v })} />
      <ChampTexte label="Carte" valeur={brouillon.carte ?? ""} onChange={(v) => setBrouillon({ ...brouillon, carte: v })} />
      <ChampTexte label="Module" valeur={brouillon.module ?? ""} onChange={(v) => setBrouillon({ ...brouillon, module: v })} />
      <Button type="submit" className="bouton">
        Appliquer
      </Button>
      {actifs.length ? (
        <Button className="bouton secondaire" onPress={() => changer({ minutes: filtres.minutes })}>
          Effacer les filtres
        </Button>
      ) : null}
    </form>
  );
}
