// Graphique accessible (ET-UI-02, EF-ACC-06) : Apache ECharts en SVG, description ARIA activée,
// motifs (decal) en plus des couleurs pour ne jamais dépendre de la seule couleur (RGAA 3.1),
// animations coupées si l'utilisateur les réduit, et bouton « Voir les données » qui affiche un
// tableau HTML des mêmes valeurs. Les couleurs viennent des jetons du thème (--estran-*).

import { useEffect, useId, useRef, useState } from "react";
import { Button } from "react-aria-components";
import * as echarts from "echarts/core";
import { BarChart, LineChart } from "echarts/charts";
import {
  AriaComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from "echarts/components";
import { SVGRenderer } from "echarts/renderers";

echarts.use([
  BarChart,
  LineChart,
  AriaComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
  SVGRenderer,
]);

export type Serie = { nom: string; valeurs: (number | null)[] };

type Props = {
  titre: string;
  /** Résumé en une phrase, lu par les lecteurs d'écran à la place du dessin. */
  description: string;
  /** « aires-empilees » : diagramme de flux cumulé (une aire par état). */
  type: "barres-empilees" | "courbes" | "aires-empilees";
  categories: string[];
  series: Serie[];
  formatValeur?: (v: number) => string;
  /** Lignes horizontales de repère (seuil d'alerte, plafond…). */
  seuils?: { valeur: number; libelle: string }[];
  min?: number;
  max?: number;
  hauteur?: number;
  /** Intitulé de la première colonne du tableau des données. */
  enteteCategories?: string;
};

const JETONS_SERIES = ["accent", "info", "succes", "alerte", "erreur", "lien", "texte-attenue"];

function jeton(nom: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(`--estran-${nom}`).trim();
}

export function mouvementReduit(): boolean {
  const duree = jeton("animation-duree-courte");
  return (
    window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
    duree === "0s" ||
    duree === "0ms"
  );
}

/** Recalcule quand la feuille du thème change (apparence, schéma du système). */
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

export function Graphique({
  titre,
  description,
  type,
  categories,
  series,
  formatValeur = (v) => v.toLocaleString("fr-FR"),
  seuils = [],
  min,
  max,
  hauteur = 260,
  enteteCategories = "Date",
}: Props) {
  const conteneur = useRef<HTMLDivElement>(null);
  const instance = useRef<echarts.ECharts | null>(null);
  const [donneesVisibles, setDonneesVisibles] = useState(false);
  const idTableau = useId();
  const versionTheme = useVersionTheme();

  useEffect(() => {
    const element = conteneur.current;
    if (!element) return undefined;
    const graphique = echarts.init(element, null, { renderer: "svg" });
    instance.current = graphique;
    const observateur = new ResizeObserver(() => graphique.resize());
    observateur.observe(element);
    // Infobulle du survol masquable par Échap sans bouger le pointeur (RGAA 10.13).
    const echap = (e: KeyboardEvent) => {
      if (e.key === "Escape") graphique.dispatchAction({ type: "hideTip" });
    };
    document.addEventListener("keydown", echap);
    return () => {
      document.removeEventListener("keydown", echap);
      observateur.disconnect();
      graphique.dispose();
      instance.current = null;
    };
  }, []);

  useEffect(() => {
    const graphique = instance.current;
    if (!graphique) return;
    const texte = jeton("couleur-texte") || "#1a1a1a";
    const attenue = jeton("couleur-texte-attenue") || texte;
    const separateur = jeton("couleur-separateur") || "#ccc";
    const surface = jeton("couleur-surface-relevee") || jeton("couleur-surface") || "#fff";
    const police = getComputedStyle(document.body).fontFamily;
    const couleurs = JETONS_SERIES.map((n) => jeton(`couleur-${n}`)).filter(Boolean);
    const empilees = type === "barres-empilees";
    const aires = type === "aires-empilees";
    graphique.setOption(
      {
        animation: !mouvementReduit(),
        color: couleurs.length ? couleurs : undefined,
        textStyle: { color: texte, fontFamily: police },
        aria: { enabled: true, label: { description }, decal: { show: true } },
        grid: { left: 8, right: 16, top: series.length > 1 ? 40 : 16, bottom: 8, containLabel: true },
        legend: series.length > 1 ? { top: 0, textStyle: { color: texte } } : { show: false },
        tooltip: {
          trigger: "axis",
          // Le pointeur peut passer sur l'infobulle sans la faire disparaître (RGAA 10.13).
          enterable: true,
          backgroundColor: surface,
          borderColor: separateur,
          textStyle: { color: texte },
          valueFormatter: (v: unknown) => (typeof v === "number" ? formatValeur(v) : "—"),
        },
        xAxis: {
          type: "category",
          data: categories,
          axisLabel: { color: attenue },
          axisLine: { lineStyle: { color: separateur } },
        },
        yAxis: {
          type: "value",
          min,
          max,
          axisLabel: { color: attenue, formatter: (v: number) => formatValeur(v) },
          splitLine: { lineStyle: { color: separateur } },
        },
        series: series.map((s, i) => ({
          name: s.nom,
          type: empilees ? "bar" : "line",
          stack: empilees || aires ? "total" : undefined,
          areaStyle: aires ? { opacity: 0.85 } : undefined,
          data: s.valeurs,
          showSymbol: !empilees && categories.length < 40,
          connectNulls: false,
          lineStyle: empilees ? undefined : { width: aires ? 1 : 2, type: i % 2 && !aires ? "dashed" : "solid" },
          markLine:
            i === 0 && seuils.length
              ? {
                  silent: true,
                  symbol: "none",
                  lineStyle: { color: jeton("couleur-erreur") || texte, type: "dashed" },
                  label: { color: texte, formatter: "{b}" },
                  data: seuils.map((x) => ({ yAxis: x.valeur, name: x.libelle })),
                }
              : undefined,
        })),
      },
      { notMerge: true },
    );
  }, [type, categories, series, description, formatValeur, seuils, min, max, versionTheme]);

  const vide = series.length === 0 || categories.length === 0;

  return (
    <figure className="graphique">
      <figcaption className="graphique-titre">{titre}</figcaption>
      {vide ? <p className="attenue">Aucune donnée pour cette période.</p> : null}
      {/* Le dessin est une image décrite ; le SVG d'ECharts (axes, légende) est masqué aux
          technologies d'assistance, qui ont la description et le tableau des données. */}
      <div
        className="graphique-dessin"
        role="img"
        aria-label={`${titre}. ${description}`}
        style={{ display: vide ? "none" : undefined }}
      >
        <div ref={conteneur} aria-hidden="true" style={{ height: hauteur }} />
      </div>
      {vide ? null : (
        <>
          <Button
            className="bouton secondaire petit-bouton"
            aria-expanded={donneesVisibles}
            aria-controls={idTableau}
            onPress={() => setDonneesVisibles((v) => !v)}
          >
            {donneesVisibles ? "Masquer les données" : "Voir les données"}
          </Button>
          <div
            id={idTableau}
            hidden={!donneesVisibles}
            className="defilement"
            tabIndex={donneesVisibles ? 0 : undefined}
            role="region"
            aria-label={`Données : ${titre}`}
          >
            {donneesVisibles ? (
              <table className="tableau">
                <caption>{titre}</caption>
                <thead>
                  <tr>
                    <th scope="col">{enteteCategories}</th>
                    {series.map((s) => (
                      <th scope="col" key={s.nom}>
                        {s.nom}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {categories.map((c, i) => (
                    <tr key={`${c}-${i}`}>
                      <th scope="row">{c}</th>
                      {series.map((s) => {
                        const v = s.valeurs[i];
                        return <td key={s.nom}>{v === null || v === undefined ? "—" : formatValeur(v)}</td>;
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
          </div>
        </>
      )}
    </figure>
  );
}
