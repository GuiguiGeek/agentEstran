// Vue « Coûts » (EF-VIS-05) : dépenses par jour et par modèle (barres empilées), totaux par
// modèle, agent et projet, et reste des budgets en jauges (plafonds de budgets.yaml).

import { useEffect, useMemo, useState } from "react";
import { api, jourCourt, montant } from "../api";
import type { Couts, TotalCout } from "../api";
import { Liste } from "../composants/Champs";
import { Graphique } from "../composants/Graphique";
import { JaugesBudgets } from "../composants/Jauges";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

const PERIODES = [
  { id: "7", libelle: "7 derniers jours" },
  { id: "14", libelle: "14 derniers jours" },
  { id: "30", libelle: "30 derniers jours" },
  { id: "90", libelle: "90 derniers jours" },
];

function TableTotaux({ titre, entete, lignes }: { titre: string; entete: string; lignes: TotalCout[] }) {
  return (
    <div className="defilement" tabIndex={0} role="region" aria-label={titre}>
      <table className="tableau">
        <caption>{titre}</caption>
        <thead>
          <tr>
            <th scope="col">{entete}</th>
            <th scope="col">Coût</th>
            <th scope="col">Tokens</th>
          </tr>
        </thead>
        <tbody>
          {lignes.map((l) => (
            <tr key={l.nom}>
              <th scope="row">{l.nom}</th>
              <td>{montant(l.cout)}</td>
              <td>{l.tokens.toLocaleString("fr-FR")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PageCouts() {
  const { ecouter } = useDirect();
  const [jours, setJours] = useState("14");
  const [donnees, setDonnees] = useState<Couts | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let actif = true;
    api
      .couts(Number(jours))
      .then((r) => {
        if (!actif) return;
        setDonnees(r);
        setErreur(null);
      })
      .catch((e: Error) => actif && setErreur(e.message));
    return () => {
      actif = false;
    };
  }, [jours, version]);

  // Une carte qui change (fin de boucle) peut avoir consommé : on relit, au plus toutes les 5 s.
  useEffect(() => {
    let attente: number | undefined;
    const arret = ecouter({
      kanban: () => {
        if (attente !== undefined) return;
        attente = window.setTimeout(() => {
          attente = undefined;
          setVersion((v) => v + 1);
        }, 5000);
      },
    });
    return () => {
      arret();
      window.clearTimeout(attente);
    };
  }, [ecouter]);

  const categories = useMemo(() => (donnees?.jours ?? []).map(jourCourt), [donnees]);
  const description = useMemo(() => {
    if (!donnees) return "";
    const premier = donnees.par_modele[0];
    return `Total ${montant(donnees.total)} sur la période${premier ? `, dont ${montant(premier.cout)} pour ${premier.nom}` : ""}.`;
  }, [donnees]);

  return (
    <>
      <div className="barre-outils">
        <Liste label="Période" options={PERIODES} valeur={jours} onChange={setJours} />
      </div>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {donnees === null ? (
        <p>Chargement des coûts…</p>
      ) : (
        <>
          <section aria-labelledby="titre-budgets">
            <h2 id="titre-budgets">Budgets</h2>
            {donnees.budgets === null ? (
              <p>Le reste des budgets s'affiche quand l'interface est servie par le superviseur.</p>
            ) : donnees.budgets.length === 0 ? (
              <p>
                Aucun plafond de période dans <code>config/budgets.yaml</code>.
              </p>
            ) : (
              <JaugesBudgets budgets={donnees.budgets} />
            )}
          </section>
          <section aria-labelledby="titre-depenses">
            <h2 id="titre-depenses">Dépenses</h2>
            <p>
              <strong>{montant(donnees.total)}</strong> et {donnees.tokens.toLocaleString("fr-FR")} tokens
              sur la période.
            </p>
            <Graphique
              titre="Dépenses par jour et par modèle"
              description={description}
              type="barres-empilees"
              categories={categories}
              series={donnees.series}
              formatValeur={montant}
              enteteCategories="Jour"
            />
            {donnees.par_modele.length ? (
              <div className="grille-tables">
                <TableTotaux titre="Par modèle" entete="Modèle" lignes={donnees.par_modele} />
                <TableTotaux titre="Par agent" entete="Agent" lignes={donnees.par_agent} />
                <TableTotaux titre="Par projet" entete="Projet" lignes={donnees.par_projet} />
              </div>
            ) : null}
          </section>
        </>
      )}
    </>
  );
}
