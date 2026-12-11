// Tâches planifiées (étape 4.6, EF-PLA-01, EF-BUD-05) : déclencheurs de planification.yaml,
// prochaine et dernière échéance, coût mensuel estimé, déclenchement manuel.

import { useCallback, useEffect, useState } from "react";
import { Button } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { Declencheur } from "../api";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";
import { useFrequence } from "../frequences";

const LIBELLES_TYPE: Record<string, string> = {
  cron: "Horaire (cron)",
  intervalle: "Intervalle",
  date: "Date unique",
  fichier: "Fichier",
  webhook: "Webhook",
  message: "Message",
  github: "Issue GitHub",
};

export function PagePlanification() {
  const { annoncer } = useDirect();
  const [donnees, setDonnees] = useState<{ disponible: boolean; declencheurs: Declencheur[] } | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [retour, setRetour] = useState<string | null>(null);

  const charger = useCallback(() => {
    api
      .planification()
      .then((r) => {
        setDonnees(r);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  const periode = useFrequence("planification_s");
  useEffect(() => {
    charger();
    const minuterie = window.setInterval(charger, periode);
    return () => window.clearInterval(minuterie);
  }, [charger, periode]);

  async function declencher(d: Declencheur) {
    setRetour(null);
    try {
      await api.declencher(d.nom);
      const texte = `« ${d.nom} » déclenché : la carte sera créée au prochain tour du planificateur.`;
      setRetour(texte);
      annoncer(texte);
      window.setTimeout(charger, 2000);
    } catch (e) {
      setErreur((e as Error).message);
    }
  }

  if (donnees === null) {
    return erreur ? (
      <MessageErreur message={erreur} />
    ) : (
      <p>Chargement des tâches planifiées…</p>
    );
  }
  if (!donnees.disponible) {
    return <p>Les tâches planifiées sont gérées par le superviseur, arrêté ou absent de cette interface.</p>;
  }

  return (
    <>
      <p className="petit attenue">
        Déclencheurs de <code>config/planification.yaml</code>, relus à chaud.
      </p>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {retour ? (
        <p className="message succes" role="status">
          {retour}
        </p>
      ) : null}
      {donnees.declencheurs.length === 0 ? (
        <p>Aucun déclencheur configuré.</p>
      ) : (
        <div className="defilement" tabIndex={0} role="region" aria-labelledby="legende-planif">
          <table className="tableau">
            <caption id="legende-planif">{donnees.declencheurs.length} déclencheur{donnees.declencheurs.length > 1 ? "s" : ""}</caption>
            <thead>
              <tr>
                <th scope="col">Nom</th>
                <th scope="col">Type</th>
                <th scope="col">Agent et projet</th>
                <th scope="col">Prochaine</th>
                <th scope="col">Dernière</th>
                <th scope="col">Coût estimé</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {donnees.declencheurs.map((d) => (
                <tr key={d.nom}>
                  <th scope="row">
                    {d.nom}
                    {d.actif ? null : <span className="pastille attenue"> inactif</span>}
                    {d.description ? <span className="bloc petit attenue">{d.description}</span> : null}
                  </th>
                  <td>{LIBELLES_TYPE[d.type] ?? d.type}</td>
                  <td>
                    {d.agent} · {d.projet}
                  </td>
                  <td>{dateLisible(d.prochaine)}</td>
                  <td>
                    {dateLisible(d.derniere)}
                    <span className="bloc petit attenue">
                      {d.declenchements} déclenchement{d.declenchements > 1 ? "s" : ""}
                      {d.ignores ? `, ${d.ignores} ignoré${d.ignores > 1 ? "s" : ""}` : ""}
                    </span>
                  </td>
                  <td>{d.resume_cout}</td>
                  <td>
                    <Button className="bouton secondaire petit-bouton" onPress={() => void declencher(d)}>
                      Déclencher<span className="visuellement-cache"> {d.nom}</span> maintenant
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
