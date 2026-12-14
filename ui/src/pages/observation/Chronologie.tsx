// Chronologie d'activité (EF-VIS-02, ET-UI-04, ET-UI-05) : un couloir par agent et par module,
// une barre par opération, dessinés sur un canvas (10 000 spans restent fluides) ; doublé
// d'une liste textuelle virtualisée, navigable au clavier, d'où chaque ligne ouvre sa trace
// (EF-TDB-04). Un clic sur une barre du dessin ouvre aussi la trace.

import { useEffect, useMemo, useRef, useState } from "react";
import { api, dateLisible } from "../../api";
import type { SpanChrono } from "../../api";
import { useVue } from "./Filtres";
import { MessageErreur } from "../../composants/Erreur";

const HAUTEUR_COULOIR = 22;
const MARGE_GAUCHE = 150;
const HAUTEUR_LIGNE = 40;
const LIGNES_VISIBLES = 12;

function jeton(nom: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(`--estran-${nom}`).trim();
}

function useVersionTheme(): number {
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const suivante = () => setVersion((v) => v + 1);
    const lien = document.getElementById("feuille-theme");
    lien?.addEventListener("load", suivante);
    window.addEventListener("estran:theme", suivante);
    const schema = window.matchMedia("(prefers-color-scheme: dark)");
    schema.addEventListener("change", suivante);
    return () => {
      lien?.removeEventListener("load", suivante);
      window.removeEventListener("estran:theme", suivante);
      schema.removeEventListener("change", suivante);
    };
  }, []);
  return version;
}

export const duree = (ms: number) =>
  ms >= 1000 ? `${(ms / 1000).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} s` : `${Math.round(ms)} ms`;

export function lienTrace(trace: string): string {
  return `#/observation/trace/${encodeURIComponent(trace)}`;
}

export function VueChronologie() {
  const { donnees, erreur } = useVue(api.chronologie);
  if (erreur) return <MessageErreur message={erreur} />;
  if (!donnees) return <p>Chargement de la chronologie…</p>;
  const erreurs = donnees.spans.filter((s) => s.statut === "erreur").length;
  return (
    <>
      <p role="status">
        {donnees.total.toLocaleString("fr-FR")} opérations sur la période, dont {erreurs} en erreur
        {donnees.tronque ? ` ; seules les ${donnees.spans.length.toLocaleString("fr-FR")} plus récentes sont affichées` : ""}.
      </p>
      {donnees.spans.length ? (
        <>
          <Couloirs spans={donnees.spans} debut={donnees.debut} fin={donnees.fin} />
          <ListeVirtuelle spans={donnees.spans} />
        </>
      ) : (
        <p className="attenue">Aucune opération ne correspond aux filtres.</p>
      )}
    </>
  );
}

function Couloirs({ spans, debut, fin }: { spans: SpanChrono[]; debut: string; fin: string }) {
  const toile = useRef<HTMLCanvasElement>(null);
  const [largeur, setLargeur] = useState(800);
  const versionTheme = useVersionTheme();
  const couloirs = useMemo(
    () => [...new Set(spans.map((s) => `${s.agent || "superviseur"} · ${s.module}`))].sort(),
    [spans],
  );
  const t0 = new Date(debut).getTime();
  const t1 = new Date(fin).getTime();
  const plage = Math.max(1, t1 - t0);
  const hauteur = couloirs.length * HAUTEUR_COULOIR + 24;

  useEffect(() => {
    const element = toile.current?.parentElement;
    if (!element) return undefined;
    const observateur = new ResizeObserver(() => setLargeur(Math.max(320, element.clientWidth)));
    observateur.observe(element);
    return () => observateur.disconnect();
  }, []);

  useEffect(() => {
    const canvas = toile.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = largeur * ratio;
    canvas.height = hauteur * ratio;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const texte = jeton("couleur-texte") || "#1a1a1a";
    const separateur = jeton("couleur-separateur") || "#ccc";
    const ok = jeton("couleur-accent") || "#06c";
    const ko = jeton("couleur-erreur") || "#c00";
    ctx.clearRect(0, 0, largeur, hauteur);
    ctx.font = `12px ${getComputedStyle(document.body).fontFamily}`;
    ctx.textBaseline = "middle";
    const utile = largeur - MARGE_GAUCHE - 8;
    couloirs.forEach((c, i) => {
      const y = i * HAUTEUR_COULOIR;
      ctx.fillStyle = texte;
      ctx.fillText(c.length > 22 ? `${c.slice(0, 21)}…` : c, 4, y + HAUTEUR_COULOIR / 2);
      ctx.strokeStyle = separateur;
      ctx.beginPath();
      ctx.moveTo(MARGE_GAUCHE, y + HAUTEUR_COULOIR - 0.5);
      ctx.lineTo(largeur, y + HAUTEUR_COULOIR - 0.5);
      ctx.stroke();
    });
    const rang = new Map(couloirs.map((c, i) => [c, i]));
    for (const s of spans) {
      const i = rang.get(`${s.agent || "superviseur"} · ${s.module}`) ?? 0;
      const x = MARGE_GAUCHE + ((new Date(s.debut).getTime() - t0) / plage) * utile;
      const l = Math.max(2, (s.duree_ms / plage) * utile);
      const y = i * HAUTEUR_COULOIR + 4;
      if (s.statut === "erreur") {
        // Erreur : contour épais et barre creuse, lisible sans la couleur.
        ctx.strokeStyle = ko;
        ctx.lineWidth = 2;
        ctx.strokeRect(x, y, Math.max(4, l), HAUTEUR_COULOIR - 9);
        ctx.lineWidth = 1;
      } else {
        ctx.fillStyle = ok;
        ctx.fillRect(x, y, l, HAUTEUR_COULOIR - 9);
      }
    }
    ctx.fillStyle = texte;
    ctx.fillText(dateLisible(debut), MARGE_GAUCHE, hauteur - 10);
    const fin_ = dateLisible(fin);
    ctx.fillText(fin_, largeur - ctx.measureText(fin_).width - 4, hauteur - 10);
  }, [spans, couloirs, largeur, hauteur, t0, plage, debut, fin, versionTheme]);

  const ouvrir = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const i = Math.floor((e.clientY - rect.top) / HAUTEUR_COULOIR);
    const couloir = couloirs[i];
    if (!couloir || x < MARGE_GAUCHE) return;
    const utile = largeur - MARGE_GAUCHE - 8;
    const instant = t0 + ((x - MARGE_GAUCHE) / utile) * plage;
    const tolerance = (6 / utile) * plage;
    const touche = spans.find((s) => {
      if (`${s.agent || "superviseur"} · ${s.module}` !== couloir) return false;
      const d = new Date(s.debut).getTime();
      return instant >= d - tolerance && instant <= d + s.duree_ms + tolerance;
    });
    if (touche) window.location.hash = lienTrace(touche.trace);
  };

  return (
    <figure className="graphique">
      <figcaption className="graphique-titre">Couloirs d'activité par agent et par module</figcaption>
      <div className="chronologie-dessin">
        {/* Dessin seul : la liste qui suit donne les mêmes opérations en texte. */}
        <canvas
          ref={toile}
          aria-hidden="true"
          style={{ width: largeur, height: hauteur }}
          onClick={ouvrir}
          className="chronologie-toile"
        />
      </div>
    </figure>
  );
}

function ListeVirtuelle({ spans }: { spans: SpanChrono[] }) {
  const [haut, setHaut] = useState(0);
  const recents = useMemo(() => [...spans].reverse(), [spans]);
  const premier = Math.max(0, Math.floor(haut / HAUTEUR_LIGNE) - 4);
  const dernier = Math.min(recents.length, premier + LIGNES_VISIBLES + 8);
  const visibles = recents.slice(premier, dernier);
  return (
    <section aria-labelledby="titre-liste-operations">
      <h2 id="titre-liste-operations">Liste des opérations</h2>
      <div
        className="defilement liste-virtuelle"
        style={{ maxHeight: HAUTEUR_LIGNE * LIGNES_VISIBLES + 48 }}
        onScroll={(e) => setHaut(e.currentTarget.scrollTop)}
        tabIndex={0}
        role="region"
        aria-label="Opérations, de la plus récente à la plus ancienne"
      >
        <table className="tableau" aria-rowcount={recents.length + 1}>
          <caption className="visuellement-cache">Opérations, de la plus récente à la plus ancienne</caption>
          <thead>
            <tr aria-rowindex={1}>
              <th scope="col">Début</th>
              <th scope="col">Agent</th>
              <th scope="col">Opération</th>
              <th scope="col">Durée</th>
              <th scope="col">Statut</th>
              <th scope="col">Trace</th>
            </tr>
          </thead>
          <tbody>
            {premier > 0 ? <tr aria-hidden="true" style={{ height: premier * HAUTEUR_LIGNE }} /> : null}
            {visibles.map((s, i) => (
              <tr key={s.id} aria-rowindex={premier + i + 2} style={{ height: HAUTEUR_LIGNE }}>
                <td>{dateLisible(s.debut)}</td>
                <td>{s.agent || "superviseur"}</td>
                <td>{s.nom}</td>
                <td>{duree(s.duree_ms)}</td>
                <td>
                  <span className={`pastille ${s.statut === "erreur" ? "erreur" : "succes"}`}>
                    {s.statut === "erreur" ? "Erreur" : "OK"}
                  </span>
                </td>
                <td>
                  <a href={lienTrace(s.trace)}>
                    Ouvrir<span className="visuellement-cache"> la trace de {s.nom}</span>
                  </a>
                </td>
              </tr>
            ))}
            {dernier < recents.length ? (
              <tr aria-hidden="true" style={{ height: (recents.length - dernier) * HAUTEUR_LIGNE }} />
            ) : null}
          </tbody>
        </table>
      </div>
    </section>
  );
}
