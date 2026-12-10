// Configuration guidée (EF-INS-04, ADR 0043) : où en est l'assistant de premier lancement, et
// reprise des étapes passées.

import { useEffect, useState } from "react";
import { Button } from "react-aria-components";
import { assistant } from "../api";
import type { EtatAssistant } from "../api";

const LIBELLES: Record<string, string> = { a_faire: "À faire", faite: "Faite", passee: "Passée" };

export function PageConfiguration() {
  const [etat, setEtat] = useState<EtatAssistant | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    assistant
      .etat()
      .then(setEtat)
      .catch((e: Error) => setErreur(e.message));
  }, []);

  if (erreur) return <p className="message erreur">{erreur}</p>;
  if (!etat) return <p>Chargement…</p>;
  if (!etat.disponible) return <p>L'assistant de configuration n'est pas disponible ici.</p>;

  return (
    <section aria-labelledby="titre-assistant" className="carte-surface">
      <h2 id="titre-assistant">Assistant de premier lancement</h2>
      <table className="tableau">
        <caption className="visuellement-cache">Étapes de la configuration et leur état</caption>
        <thead>
          <tr>
            <th scope="col">Étape</th>
            <th scope="col">État</th>
          </tr>
        </thead>
        <tbody>
          {etat.etapes.map((e) => (
            <tr key={e.id}>
              <th scope="row">{e.titre}</th>
              <td>
                <span className={`pastille ${e.statut === "faite" ? "succes" : "attenue"}`}>{LIBELLES[e.statut]}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        {etat.passees.length
          ? `${etat.passees.length} étape(s) passée(s) : vous pouvez les faire maintenant.`
          : "Toutes les étapes sont faites ; l'assistant peut tout de même être rouvert pour changer un réglage."}
      </p>
      <div className="actions">
        <Button
          className="bouton"
          onPress={() => {
            assistant
              .reprendre()
              .then(() => window.dispatchEvent(new Event("estran:session")))
              .catch((e: Error) => setErreur(e.message));
          }}
        >
          Rouvrir l'assistant
        </Button>
      </div>
    </section>
  );
}
