// Graphe SVG accessible (ET-UI-03) : chaque nœud est un lien focusable dont le nom accessible
// donne son état en texte ; l'état se lit aussi à la forme du contour (plein, pointillé, double)
// et pas seulement à la couleur (RGAA 3.1). L'épaisseur d'un lien suit son débit. Le
// mouvement du flux respecte « réduire les animations » et peut être mis en pause (EF-ACC-07).

import { useId, useMemo, useState } from "react";
import { Button } from "react-aria-components";
import { mouvementReduit } from "./Graphique";

export type NoeudGraphe = {
  id: string;
  libelle: string;
  /** Sous-titre court affiché sous le libellé (état, volume…). */
  detail?: string;
  /** Texte complet lu par les lecteurs d'écran. */
  description: string;
  etat?: "actif" | "inactif" | "erreur" | "neutre";
  lien?: string;
  /** Appelé avant de suivre le lien (pour poser un filtre, par exemple). */
  activer?: () => void;
};

export type LienGraphe = { de: string; vers: string; poids: number; description: string };

type Props = {
  titre: string;
  noeuds: NoeudGraphe[];
  liens: LienGraphe[];
  /** Mouvement le long des liens actifs (désactivable). */
  anime?: boolean;
};

const LARGEUR = 640;
const RAYON_NOEUD = 46;

function disposition(n: number): { x: number; y: number }[] {
  if (n === 1) return [{ x: LARGEUR / 2, y: 130 }];
  const rayon = Math.min(220, 60 + n * 22);
  const hauteur = 2 * rayon + 2 * RAYON_NOEUD + 40;
  return Array.from({ length: n }, (_, i) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * i) / n;
    return { x: LARGEUR / 2 + rayon * Math.cos(angle), y: hauteur / 2 + rayon * Math.sin(angle) };
  });
}

export function Graphe({ titre, noeuds, liens, anime = true }: Props) {
  const [pause, setPause] = useState(false);
  const idTitre = useId();
  const idMarqueur = useId().replace(/:/g, "");
  const positions = useMemo(() => disposition(noeuds.length), [noeuds.length]);
  const index = new Map(noeuds.map((n, i) => [n.id, i]));
  const hauteur = noeuds.length <= 1 ? 260 : Math.max(...positions.map((p) => p.y)) + RAYON_NOEUD + 24;
  const poidsMax = Math.max(1, ...liens.map((l) => l.poids));
  const mouvement = anime && !pause && !mouvementReduit();

  if (noeuds.length === 0) return <p className="attenue">Aucun composant n'a émis sur cette période.</p>;

  return (
    <figure className="graphe">
      <figcaption id={idTitre} className="graphique-titre">
        {titre}
      </figcaption>
      {anime && !mouvementReduit() ? (
        <Button className="bouton secondaire petit-bouton" onPress={() => setPause((p) => !p)}>
          {pause ? "Reprendre l'animation" : "Mettre l'animation en pause"}
        </Button>
      ) : null}
      <svg
        viewBox={`0 0 ${LARGEUR} ${hauteur}`}
        className={`graphe-dessin${mouvement ? " anime" : ""}`}
        role="group"
        aria-labelledby={idTitre}
      >
        <defs>
          <marker id={idMarqueur} viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" className="graphe-fleche" />
          </marker>
        </defs>
        <g aria-hidden="true">
          {liens.map((l) => {
            const a = positions[index.get(l.de) ?? -1];
            const b = positions[index.get(l.vers) ?? -1];
            if (!a || !b || l.de === l.vers) return null;
            const dx = b.x - a.x;
            const dy = b.y - a.y;
            const d = Math.hypot(dx, dy) || 1;
            const ux = dx / d;
            const uy = dy / d;
            // Décalage latéral : deux liens opposés ne se superposent pas.
            const ox = -uy * 6;
            const oy = ux * 6;
            return (
              <line
                key={`${l.de}>${l.vers}`}
                x1={a.x + ux * RAYON_NOEUD + ox}
                y1={a.y + uy * RAYON_NOEUD + oy}
                x2={b.x - ux * (RAYON_NOEUD + 4) + ox}
                y2={b.y - uy * (RAYON_NOEUD + 4) + oy}
                className="graphe-lien"
                strokeWidth={1.5 + (6 * l.poids) / poidsMax}
                markerEnd={`url(#${idMarqueur})`}
              />
            );
          })}
        </g>
        {noeuds.map((n, i) => {
          const p = positions[i];
          if (!p) return null;
          const affiche = n.libelle.length > 14 ? `${n.libelle.slice(0, 13)}…` : n.libelle;
          // Le nom accessible commence par le texte visible (WCAG 2.5.3).
          const nom = `${affiche}${n.detail ? ` ${n.detail}` : ""}. ${n.description}`;
          const contenu = (
            <>
              <circle cx={p.x} cy={p.y} r={RAYON_NOEUD} className={`graphe-noeud ${n.etat ?? "neutre"}`} />
              {n.etat === "erreur" ? (
                <circle cx={p.x} cy={p.y} r={RAYON_NOEUD - 6} className="graphe-noeud-double" />
              ) : null}
              {/* Un seul texte (libellé puis détail) : le nom accessible le contient tel quel. */}
              <text x={p.x} y={p.y - 2} textAnchor="middle" className="graphe-libelle">
                {affiche}
                {n.detail ? (
                  <tspan x={p.x} dy={18} className="graphe-detail">
                    {` ${n.detail}`}
                  </tspan>
                ) : null}
              </text>
            </>
          );
          return n.lien ? (
            <a key={n.id} href={n.lien} aria-label={nom} className="graphe-cible" onClick={n.activer}>
              {contenu}
            </a>
          ) : (
            <g key={n.id} role="img" aria-label={nom} tabIndex={0} className="graphe-cible">
              {contenu}
            </g>
          );
        })}
      </svg>
      {liens.length ? (
        <details className="petit">
          <summary>Liste des liens ({liens.length})</summary>
          <ul className="liste-simple">
            {liens.map((l) => (
              <li key={`${l.de}>${l.vers}`}>{l.description}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </figure>
  );
}
