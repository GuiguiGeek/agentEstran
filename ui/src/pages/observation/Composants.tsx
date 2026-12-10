// Carte des composants (EF-VIS-01, ET-OBS-08) : état de chaque module de chaque agent (actif,
// inactif, en erreur) et flux entre modules, un graphe par agent. Un module mène à la
// chronologie filtrée sur lui, d'où l'on ouvre chaque trace (EF-TDB-04).

import { api, dateLisible, LIBELLES_ETATS_AGENT } from "../../api";
import type { NoeudModule } from "../../api";
import { Graphe } from "../../composants/Graphe";
import { useFiltres, useVue } from "./Filtres";
import { MessageErreur } from "../../composants/Erreur";

const LIBELLES = { actif: "actif", inactif: "inactif", erreur: "en erreur" } as const;

export function VueComposants() {
  const { donnees, erreur } = useVue(api.vueCarte);
  const { filtres, changer } = useFiltres();

  if (erreur) return <MessageErreur message={erreur} />;
  if (!donnees) return <p>Chargement de la carte…</p>;

  const parAgent = new Map<string, NoeudModule[]>();
  for (const m of donnees.modules) parAgent.set(m.agent, [...(parAgent.get(m.agent) ?? []), m]);
  const enErreur = donnees.modules.filter((m) => m.etat === "erreur").length;
  const actifs = donnees.modules.filter((m) => m.etat === "actif").length;

  return (
    <>
      <p role="status">
        {donnees.modules.length} modules vus sur la période : {actifs} actifs, {enErreur} en erreur.
      </p>
      {donnees.agents.map((agent) => {
        const modules = parAgent.get(agent.cle) ?? [];
        const flux = donnees.flux.filter((f) => f.agent === agent.cle);
        return (
          <section key={agent.cle || "superviseur"} aria-labelledby={`agent-${agent.cle || "superviseur"}`}>
            <h2 id={`agent-${agent.cle || "superviseur"}`}>
              {agent.cle ? `Agent ${agent.nom}` : "Superviseur"}{" "}
              <span className="pastille attenue petit">
                {LIBELLES_ETATS_AGENT[agent.etat] ?? (agent.etat === "superviseur" ? "Processus principal" : agent.etat)}
              </span>
            </h2>
            <Graphe
              titre={`Modules de ${agent.cle ? agent.nom : "superviseur"} et appels entre eux`}
              noeuds={modules.map((m) => ({
                id: m.module,
                libelle: m.module,
                detail: `${LIBELLES[m.etat]} · ${m.spans}`,
                etat: m.etat,
                description: `Module ${m.module} : ${LIBELLES[m.etat]}, ${m.spans} opérations dont ${m.erreurs} en erreur, dernière le ${dateLisible(m.dernier)}. Ouvrir sa chronologie.`,
                lien: "#/observation/chronologie",
                activer: () => changer({ ...filtres, agent: agent.cle || undefined, module: m.module }),
              }))}
              liens={flux.map((f) => ({
                de: f.de,
                vers: f.vers,
                poids: f.nombre,
                description: `${f.de} appelle ${f.vers} : ${f.nombre} fois.`,
              }))}
            />
          </section>
        );
      })}
    </>
  );
}
