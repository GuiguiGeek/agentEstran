// Vue « Machine » (EF-VIS-11) : processeur, mémoire, disque et température, relevés toutes les
// 10 s par le superviseur (ET-OBS-05) ; jauges du dernier relevé et courbes de la période.

import { useEffect, useMemo, useState } from "react";
import { api, dateLisible, heureCourte, jourCourt } from "../api";
import type { Machine } from "../api";
import { JaugesMachine } from "../composants/Jauges";
import { Liste } from "../composants/Champs";
import { Graphique } from "../composants/Graphique";
import { MessageErreur } from "../composants/Erreur";
import { useFrequence } from "../frequences";

const PERIODES = [
  { id: "60", libelle: "Dernière heure" },
  { id: "360", libelle: "6 dernières heures" },
  { id: "1440", libelle: "24 dernières heures" },
  { id: "10080", libelle: "7 derniers jours" },
];

const pourcent = (v: number) => `${Math.round(v)} %`;
const degres = (v: number) => `${v.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} °C`;

export function PageMachine() {
  const [minutes, setMinutes] = useState("60");
  const [donnees, setDonnees] = useState<Machine | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  const periode = useFrequence("machine_s");
  useEffect(() => {
    let actif = true;
    const charger = () =>
      api
        .machine(Number(minutes))
        .then((r) => {
          if (!actif) return;
          setDonnees(r);
          setErreur(null);
        })
        .catch((e: Error) => actif && setErreur(e.message));
    void charger();
    const minuterie = window.setInterval(() => void charger(), periode);
    return () => {
      actif = false;
      window.clearInterval(minuterie);
    };
  }, [minutes, periode]);

  const vue = useMemo(() => {
    const points = donnees?.points ?? [];
    const plusieursJours = Number(minutes) > 1440;
    const categories = points.map((p) =>
      plusieursJours ? `${jourCourt(p.instant.slice(0, 10))} ${heureCourte(p.instant)}` : heureCourte(p.instant),
    );
    const temperatures = points.map((p) => p.temperature);
    const max = (cle: "cpu" | "ram" | "disque") => Math.round(Math.max(0, ...points.map((p) => p[cle])));
    return {
      categories,
      series: [
        { nom: "Processeur", valeurs: points.map((p) => p.cpu) },
        { nom: "Mémoire", valeurs: points.map((p) => p.ram) },
        { nom: "Disque", valeurs: points.map((p) => p.disque) },
      ],
      temperature: temperatures.some((t) => t !== null) ? [{ nom: "Température", valeurs: temperatures }] : [],
      description: points.length
        ? `${points.length} relevés. Maximum : processeur ${max("cpu")} %, mémoire ${max("ram")} %, disque ${max("disque")} %.`
        : "Aucun relevé.",
    };
  }, [donnees, minutes]);

  return (
    <>
      <div className="barre-outils">
        <Liste label="Période" options={PERIODES} valeur={minutes} onChange={setMinutes} />
      </div>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {donnees === null ? (
        <p>Chargement des relevés…</p>
      ) : donnees.dernier === null ? (
        <p>
          Aucun relevé pour l'instant : le superviseur relève la machine toutes les 10 s quand il
          tourne (<code>telemetrie.machine_intervalle_s</code>).
        </p>
      ) : (
        <>
          <section aria-labelledby="titre-maintenant">
            <h2 id="titre-maintenant">Dernier relevé</h2>
            <p className="petit attenue">Relevé le {dateLisible(donnees.dernier.instant)}.</p>
            <JaugesMachine dernier={donnees.dernier} />
          </section>
          <section aria-labelledby="titre-evolution">
            <h2 id="titre-evolution">Évolution</h2>
            <Graphique
              titre="Occupation de la machine (%)"
              description={vue.description}
              type="courbes"
              categories={vue.categories}
              series={vue.series}
              formatValeur={pourcent}
              min={0}
              max={100}
              enteteCategories="Heure"
            />
            {vue.temperature[0] ? (
              <Graphique
                titre="Température du processeur (°C)"
                description={`Maximum ${Math.max(...(vue.temperature[0].valeurs.filter((v) => v !== null) as number[]))} °C.`}
                type="courbes"
                categories={vue.categories}
                series={vue.temperature}
                formatValeur={degres}
                enteteCategories="Heure"
              />
            ) : null}
          </section>
        </>
      )}
    </>
  );
}
