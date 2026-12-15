// Coquille adaptative (ADR 0082) : trois paliers de largeur et un menu réductible.
// - téléphone (< 40rem) : barre du haut compacte, navigation dans un tiroir ;
// - tablette (40 à 64rem) : rail d'icônes par défaut ;
// - bureau (≥ 64rem) : barre latérale complète par défaut.
// Le choix « réduit » ou « déplié » est mémorisé par appareil (dans ce navigateur), pas dans
// les réglages communs : on peut vouloir le rail sur un portable et le menu complet ailleurs.

import { useCallback, useEffect, useState } from "react";
import type { ReactElement, ReactNode } from "react";
import { Tooltip, TooltipTrigger } from "react-aria-components";

export type Largeur = "telephone" | "tablette" | "bureau";
export type PreferenceMenu = "reduit" | "deplie";

const TELEPHONE = "(max-width: 39.99rem)";
const BUREAU = "(min-width: 64rem)";
/** Clé du choix mémorisé dans ce navigateur. */
export const CLE_MENU = "estran.menu";

function largeurCourante(): Largeur {
  if (window.matchMedia(TELEPHONE).matches) return "telephone";
  return window.matchMedia(BUREAU).matches ? "bureau" : "tablette";
}

/** Palier de largeur de la fenêtre, suivi en direct (rotation, redimensionnement, zoom). */
export function useLargeur(): Largeur {
  const [largeur, setLargeur] = useState<Largeur>(largeurCourante);
  useEffect(() => {
    const requetes = [TELEPHONE, BUREAU].map((r) => window.matchMedia(r));
    const suivre = () => setLargeur(largeurCourante());
    requetes.forEach((r) => r.addEventListener("change", suivre));
    return () => requetes.forEach((r) => r.removeEventListener("change", suivre));
  }, []);
  return largeur;
}

function lirePreference(): PreferenceMenu | null {
  try {
    const valeur = window.localStorage.getItem(CLE_MENU);
    return valeur === "reduit" || valeur === "deplie" ? valeur : null;
  } catch {
    return null; // stockage refusé (navigation privée stricte) : défaut selon la largeur
  }
}

/** Menu réduit ou non : le choix mémorisé, sinon réduit sur tablette, déplié sur bureau. */
export function useMenuReduit(largeur: Largeur): [boolean, () => void] {
  const [preference, setPreference] = useState<PreferenceMenu | null>(lirePreference);
  const reduit = largeur !== "telephone" && (preference ? preference === "reduit" : largeur === "tablette");
  const basculer = useCallback(() => {
    const suivante: PreferenceMenu = reduit ? "deplie" : "reduit";
    setPreference(suivante);
    try {
      window.localStorage.setItem(CLE_MENU, suivante);
    } catch {
      // choix gardé pour la session seulement
    }
  }, [reduit]);
  return [reduit, basculer];
}

/** Info-bulle d'un lien ou bouton du rail : au survol et au focus, masquable par Échap,
 * survolable (RGAA 10.13). Le nom accessible reste porté par le contrôle lui-même. */
export function AvecBulle({ texte, actif, children }: { texte: string; actif: boolean; children: ReactElement }) {
  if (!actif) return children;
  return (
    <TooltipTrigger delay={250} closeDelay={150}>
      {children}
      <Tooltip className="bulle-rail" placement="end" offset={8}>
        {texte}
      </Tooltip>
    </TooltipTrigger>
  );
}

/** Logo d'Estran (la mer qui se retire sur le sable), aux couleurs du thème. */
export function Logo({ children }: { children?: ReactNode }) {
  return (
    <span className="logo">
      <svg viewBox="0 0 32 32" aria-hidden="true" focusable="false">
        <rect className="logo-mer" width="32" height="32" rx="7" />
        <path className="logo-sable" d="M0 18c5-2 10 2 16 0s11-2 16 0v14H0z" />
        <path className="logo-ecume" d="M0 18c5-2 10 2 16 0s11-2 16 0" />
        <path className="logo-vague" d="M5 12c4-1.5 7 1.5 11 0s7-1.5 11 0" />
      </svg>
      {children}
    </span>
  );
}
