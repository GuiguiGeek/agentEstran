// Journal : derniers spans de télémétrie, filtrables, actualisés en direct (désactivable).

import { useEffect, useState } from "react";
import { Label, Switch } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { Span } from "../api";
import { Liste } from "../composants/Champs";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

const TOUS = "__tous__";
const MAXIMUM = 500;
const LIBELLES_STATUT: Record<string, string> = { ok: "Réussi", erreur: "Erreur" };

function resume(span: Span): string {
  const attrs = Object.entries(span.attributs)
    .filter(([cle]) => !["agent", "projet", "carte", "boucle", "tour"].includes(cle))
    .slice(0, 4)
    .map(([cle, v]) => `${cle} : ${typeof v === "string" ? v : JSON.stringify(v)}`);
  return attrs.join(" · ");
}

export function PageJournal() {
  const { etat, ecouter, annoncer } = useDirect();
  const [agent, setAgent] = useState(TOUS);
  const [statut, setStatut] = useState(TOUS);
  const [direct, setDirect] = useState(true);
  const [spans, setSpans] = useState<Span[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    let actif = true;
    api
      .journal({
        agent: agent === TOUS ? undefined : agent,
        statut: statut === TOUS ? undefined : statut,
      })
      .then((r) => {
        if (!actif) return;
        setSpans(r.spans);
        setErreur(null);
      })
      .catch((e: Error) => {
        if (actif) setErreur(e.message);
      });
    return () => {
      actif = false;
    };
  }, [agent, statut]);

  useEffect(() => {
    if (!direct) return undefined;
    return ecouter({
      journal: (nouveaux) => {
        const retenus = nouveaux.filter(
          (s) => (agent === TOUS || s.agent === agent) && (statut === TOUS || s.statut === statut),
        );
        if (retenus.length === 0) return;
        setSpans((avant) => {
          const deja = new Set((avant ?? []).map((s) => s.id));
          const uniques = retenus.filter((s) => !deja.has(s.id));
          return uniques.length ? [...uniques, ...(avant ?? [])].slice(0, MAXIMUM) : (avant ?? []);
        });
        const erreurs = retenus.filter((s) => s.statut === "erreur").length;
        if (erreurs > 0) annoncer(erreurs === 1 ? "Une nouvelle erreur au journal." : `${erreurs} nouvelles erreurs au journal.`);
      },
    });
  }, [direct, agent, statut, ecouter, annoncer]);

  const agents = etat?.agents.map((a) => a.nom) ?? [];

  return (
    <>
      <div className="barre-outils">
        <Liste
          label="Agent"
          options={[
            { id: TOUS, libelle: "Tous les agents" },
            ...agents.map((a) => ({ id: a, libelle: a })),
          ]}
          valeur={agent}
          onChange={setAgent}
        />
        <Liste
          label="Statut"
          options={[
            { id: TOUS, libelle: "Tous" },
            { id: "erreur", libelle: "Erreurs seulement" },
            { id: "ok", libelle: "Réussis seulement" },
          ]}
          valeur={statut}
          onChange={setStatut}
        />
        <Switch className="interrupteur" isSelected={direct} onChange={setDirect}>
          <span className="interrupteur-piste" aria-hidden="true">
            <span className="interrupteur-curseur" />
          </span>
          <Label elementType="span">Actualisation automatique</Label>
        </Switch>
      </div>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {spans === null ? (
        <p>Chargement du journal…</p>
      ) : spans.length === 0 ? (
        <p>Aucun événement enregistré pour ces filtres.</p>
      ) : (
        <div className="defilement" tabIndex={0} role="region" aria-labelledby="legende-journal">
          <table className="tableau">
            <caption id="legende-journal">
              {spans.length} événements, du plus récent au plus ancien
            </caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Statut</th>
                <th scope="col">Agent</th>
                <th scope="col">Événement</th>
                <th scope="col">Durée</th>
                <th scope="col">Détails</th>
              </tr>
            </thead>
            <tbody>
              {spans.map((s) => (
                <tr key={s.id}>
                  <td>{dateLisible(s.debut)}</td>
                  <td>
                    <span className={`pastille ${s.statut === "erreur" ? "erreur" : "succes"}`}>
                      {LIBELLES_STATUT[s.statut] ?? s.statut}
                    </span>
                  </td>
                  <td>{s.agent ?? "—"}</td>
                  <td>
                    <code>{s.nom}</code>
                  </td>
                  <td>{s.duree_ms === null ? "—" : `${Math.round(s.duree_ms)} ms`}</td>
                  <td className="details-span">{resume(s) || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
