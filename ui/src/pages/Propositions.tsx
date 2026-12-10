// Propositions de la recherche proactive (étape 4.7, ADR 0033) : cartes « Bloqué » proposées par
// un agent pendant une session en lecture seule. Accepter = débloquer vers « À faire » ;
// refuser = annuler.

import { useCallback, useEffect, useState } from "react";
import { Button } from "react-aria-components";
import { api } from "../api";
import type { Proposition } from "../api";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

export function PagePropositions() {
  const { ecouter, annoncer } = useDirect();
  const [propositions, setPropositions] = useState<Proposition[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState<string | null>(null);

  const charger = useCallback(() => {
    api
      .propositions()
      .then((r) => {
        setPropositions(r.propositions);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  useEffect(charger, [charger]);
  useEffect(() => ecouter({ kanban: charger }), [ecouter, charger]);

  async function decider(p: Proposition, accepter: boolean) {
    setEnCours(p.id);
    try {
      await api.transitionner(
        p.agent,
        p.id,
        accepter ? "a_faire" : "annule",
        accepter ? "Proposition acceptée." : "Proposition refusée.",
      );
      annoncer(`Proposition « ${p.titre} » ${accepter ? "acceptée" : "refusée"}.`);
      charger();
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(null);
    }
  }

  return (
    <>
      <p className="petit attenue">
        Idées laissées par la recherche proactive (<code>config/proactif.yaml</code>). Accepter une
        proposition la met dans « À faire » ; la refuser l'annule.
      </p>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {propositions === null ? (
        <p>Chargement des propositions…</p>
      ) : propositions.length === 0 ? (
        <p>Aucune proposition en attente.</p>
      ) : (
        <ul className="liste-propositions">
          {propositions.map((p) => (
            <li key={p.id}>
              <article className="fiche-carte">
                <h2 className="fiche-alerte-titre">{p.titre}</h2>
                <p className="petit attenue">
                  Agent {p.agent} · projet {p.projet}
                  {p.rapport ? ` · issue du rapport « ${p.rapport} »` : ""}
                </p>
                {p.description ? <p>{p.description}</p> : null}
                {p.motif ? <p className="petit">{p.motif.replace(/^\[proposition\]\s*/, "")}</p> : null}
                <div className="actions">
                  <Button className="bouton" isDisabled={enCours === p.id} onPress={() => void decider(p, true)}>
                    Accepter<span className="visuellement-cache"> : {p.titre}</span>
                  </Button>
                  <Button
                    className="bouton secondaire"
                    isDisabled={enCours === p.id}
                    onPress={() => void decider(p, false)}
                  >
                    Refuser<span className="visuellement-cache"> : {p.titre}</span>
                  </Button>
                </div>
              </article>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
