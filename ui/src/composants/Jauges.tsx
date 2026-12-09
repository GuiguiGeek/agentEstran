// Jauges accessibles (EF-VIS-05, EF-VIS-11) : élément <meter> natif, valeur dite en texte.
// Sans ECharts : le tableau de bord les affiche sans charger la bibliothèque des graphiques.

import { useId } from "react";
import { montant } from "../api";
import type { EtatBudget, Machine } from "../api";

const pourcent = (v: number) => `${Math.round(v)} %`;
const degres = (v: number) => `${v.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} °C`;

/** Jauge accessible : élément <meter> natif, valeur et seuils dits en texte. */
export function Jauge({
  libelle,
  valeur,
  max,
  texte,
  haut,
  optimum = 0,
}: {
  libelle: string;
  valeur: number;
  max: number;
  texte: string;
  haut?: number;
  optimum?: number;
}) {
  const id = useId();
  const fraction = max > 0 ? valeur / max : 0;
  const etat = haut !== undefined && valeur >= max ? "erreur" : haut !== undefined && valeur >= haut ? "alerte" : "succes";
  return (
    <div className="jauge">
      <div className="jauge-entete">
        <span id={id}>{libelle}</span>
        <span className="jauge-valeur">{texte}</span>
      </div>
      <meter
        aria-labelledby={id}
        className={`jauge-barre ${etat}`}
        min={0}
        max={max}
        value={Math.min(valeur, max)}
        high={haut}
        optimum={optimum}
        title={`${Math.round(fraction * 100)} %`}
      />
    </div>
  );
}

export function JaugesMachine({ dernier }: { dernier: NonNullable<Machine["dernier"]> }) {
  return (
    <div className="grille-jauges">
      <Jauge libelle="Processeur" valeur={dernier.cpu} max={100} haut={85} texte={pourcent(dernier.cpu)} />
      <Jauge
        libelle="Mémoire"
        valeur={dernier.ram}
        max={100}
        haut={85}
        texte={`${pourcent(dernier.ram)} (${Math.round(dernier.ram_utilisee_mo)} Mo sur ${Math.round(dernier.ram_totale_mo)})`}
      />
      <Jauge
        libelle="Disque des données"
        valeur={dernier.disque}
        max={100}
        haut={90}
        texte={`${pourcent(dernier.disque)} (${dernier.disque_libre_go.toLocaleString("fr-FR")} Go libres)`}
      />
      {dernier.temperature !== null ? (
        <Jauge libelle="Température" valeur={dernier.temperature} max={100} haut={80} texte={degres(dernier.temperature)} />
      ) : (
        <p className="petit attenue">Température non fournie par ce système.</p>
      )}
    </div>
  );
}

const PERIODES_BUDGET: Record<string, string> = { jour: "du jour", mois: "du mois", total: "total" };

export function libelleBudget(b: EtatBudget): string {
  const qui = b.portee === "global" ? "Toute l'installation" : `${b.portee === "agent" ? "Agent" : "Projet"} ${b.cible}`;
  return `${qui}, budget ${PERIODES_BUDGET[b.periode] ?? b.periode}${b.mesure === "tokens" ? " (tokens)" : ""}`;
}

export function JaugesBudgets({ budgets }: { budgets: EtatBudget[] }) {
  return (
    <div className="grille-jauges">
      {budgets.map((b) => (
        <Jauge
          key={`${b.portee}-${b.cible}-${b.periode}-${b.mesure}`}
          libelle={libelleBudget(b)}
          valeur={b.consomme}
          max={b.limite}
          haut={b.limite * 0.8}
          texte={
            b.mesure === "tokens"
              ? `${Math.round(b.consomme).toLocaleString("fr-FR")} sur ${b.limite.toLocaleString("fr-FR")} (${Math.round(b.fraction * 100)} %)`
              : `${montant(b.consomme)} sur ${montant(b.limite)} (${Math.round(b.fraction * 100)} %)`
          }
        />
      ))}
    </div>
  );
}
