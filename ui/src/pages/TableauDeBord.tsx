// Tableau de bord (EF-TDB-01, 02, 05) : vue d'ensemble en direct. Alertes ouvertes, agents,
// budgets, machine, propositions et prochaines tâches planifiées, avec un lien vers chaque vue.

import { useCallback, useEffect, useState } from "react";
import { api, dateLisible, LIBELLES_ETATS_AGENT, montant } from "../api";
import type { Alertes, Couts, Declencheur, Machine } from "../api";
import { useDirect } from "../direct";
import { FicheAlerte } from "./Alertes";
import { JaugesBudgets, JaugesMachine } from "../composants/Jauges";
import { useFrequence } from "../frequences";

type Resume = {
  alertes: Alertes | null;
  couts: Couts | null;
  machine: Machine | null;
  propositions: number | null;
  taches: Declencheur[] | null;
};

const VIDE: Resume = { alertes: null, couts: null, machine: null, propositions: null, taches: null };

export function PageTableauDeBord() {
  const { etat, ecouter } = useDirect();
  const [resume, setResume] = useState<Resume>(VIDE);
  const [charge, setCharge] = useState(false);

  const charger = useCallback(() => {
    // Chaque bloc se charge seul : une source indisponible n'empêche pas les autres.
    void Promise.allSettled([
      api.alertes(),
      api.couts(1),
      api.machine(15),
      api.propositions(),
      api.planification(),
    ]).then(([alertes, couts, machine, propositions, planification]) => {
      setResume({
        alertes: alertes.status === "fulfilled" ? alertes.value : null,
        couts: couts.status === "fulfilled" ? couts.value : null,
        machine: machine.status === "fulfilled" ? machine.value : null,
        propositions: propositions.status === "fulfilled" ? propositions.value.propositions.length : null,
        taches:
          planification.status === "fulfilled" && planification.value.disponible
            ? planification.value.declencheurs
                .filter((d) => d.actif && d.prochaine)
                .sort((a, b) => (a.prochaine ?? "").localeCompare(b.prochaine ?? ""))
                .slice(0, 5)
            : null,
      });
      setCharge(true);
    });
  }, []);

  const periode = useFrequence("tableau_de_bord_s");
  useEffect(() => {
    charger();
    const minuterie = window.setInterval(charger, periode);
    return () => window.clearInterval(minuterie);
  }, [charger, periode]);
  useEffect(() => ecouter({ alertes: charger }), [ecouter, charger]);

  if (!charge) return <p>Chargement du tableau de bord…</p>;

  const agents = etat?.agents ?? [];
  const actives = resume.alertes?.actives ?? [];

  return (
    <div className="tableau-de-bord">
      <section className="carte-surface" aria-labelledby="tdb-alertes">
        <h2 id="tdb-alertes">Alertes ouvertes ({actives.length})</h2>
        {actives.length === 0 ? (
          <p>Aucune alerte ouverte.</p>
        ) : (
          <div className="liste-alertes">
            {actives.slice(0, 3).map((a) => (
              <FicheAlerte key={a.id} alerte={a} />
            ))}
          </div>
        )}
        <p>
          <a href="#/alertes">Toutes les alertes</a>
        </p>
      </section>

      <section className="carte-surface" aria-labelledby="tdb-agents">
        <h2 id="tdb-agents">Agents</h2>
        {agents.length === 0 ? (
          <p>Aucun agent.</p>
        ) : (
          <ul className="liste-simple">
            {agents.map((a) => (
              <li key={a.nom}>
                <strong>{a.nom}</strong> : {LIBELLES_ETATS_AGENT[a.etat] ?? a.etat}
                {a.motif_suspension ? ` (${a.motif_suspension})` : ""}
              </li>
            ))}
          </ul>
        )}
        <p>
          <a href="#/agents">Agents et commandes</a> · <a href="#/kanban">Travaux en cours</a>
        </p>
      </section>

      <section className="carte-surface" aria-labelledby="tdb-couts">
        <h2 id="tdb-couts">Coûts du jour</h2>
        {resume.couts === null ? (
          <p>Coûts indisponibles.</p>
        ) : (
          <>
            <p>
              <strong>{montant(resume.couts.total)}</strong> dépensés aujourd'hui (UTC).
            </p>
            {resume.couts.budgets?.length ? <JaugesBudgets budgets={resume.couts.budgets} /> : null}
          </>
        )}
        <p>
          <a href="#/couts">Détail des coûts</a>
        </p>
      </section>

      <section className="carte-surface" aria-labelledby="tdb-machine">
        <h2 id="tdb-machine">Machine</h2>
        {resume.machine?.dernier ? (
          <JaugesMachine dernier={resume.machine.dernier} />
        ) : (
          <p>Aucun relevé récent de la machine.</p>
        )}
        <p>
          <a href="#/machine">Historique de la machine</a>
        </p>
      </section>

      <section className="carte-surface" aria-labelledby="tdb-travail">
        <h2 id="tdb-travail">À venir et à décider</h2>
        <p>
          {resume.propositions === null
            ? "Propositions indisponibles."
            : resume.propositions === 0
              ? "Aucune proposition de la recherche proactive."
              : `${resume.propositions} proposition(s) de la recherche proactive à examiner.`}{" "}
          <a href="#/propositions">Propositions</a>
        </p>
        {resume.taches === null ? (
          <p>Tâches planifiées indisponibles (superviseur arrêté).</p>
        ) : resume.taches.length === 0 ? (
          <p>Aucune tâche planifiée à venir.</p>
        ) : (
          <ul className="liste-simple">
            {resume.taches.map((t) => (
              <li key={t.nom}>
                {dateLisible(t.prochaine)} : <strong>{t.nom}</strong> ({t.agent})
              </li>
            ))}
          </ul>
        )}
        <p>
          <a href="#/planification">Tâches planifiées</a>
        </p>
      </section>
    </div>
  );
}
