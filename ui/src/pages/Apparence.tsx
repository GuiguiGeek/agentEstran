// Apparence : thème, police de lisibilité et principaux réglages d'adaptation (EF-THM-07).

import { useEffect, useState } from "react";
import { Button, Form } from "react-aria-components";
import { api } from "../api";
import type { ConfigInterface, Theme } from "../api";
import { ReglagesAdaptation } from "../composants/ReglagesAdaptation";
import { useDirect } from "../direct";
import { rechargerTheme } from "../theme";

export function PageApparence() {
  const { annoncer } = useDirect();
  const [config, setConfig] = useState<ConfigInterface | null>(null);
  const [themes, setThemes] = useState<Theme[]>([]);
  const [retour, setRetour] = useState<{ texte: string; erreur: boolean } | null>(null);

  useEffect(() => {
    api
      .interface()
      .then((r) => {
        setConfig(r.config);
        setThemes(r.themes);
      })
      .catch((e: Error) => setRetour({ texte: e.message, erreur: true }));
  }, []);

  if (!config) {
    return retour ? <p className="message erreur">{retour.texte}</p> : <p>Chargement…</p>;
  }

  return (
    <Form
      className="formulaire-apparence"
      onSubmit={(e) => {
        e.preventDefault();
        api
          .enregistrerInterface(config)
          .then(() => {
            rechargerTheme();
            setRetour({ texte: "Apparence enregistrée et appliquée.", erreur: false });
            annoncer("Apparence enregistrée et appliquée.");
          })
          .catch((err: Error) => setRetour({ texte: err.message, erreur: true }));
      }}
    >
      <ReglagesAdaptation config={config} setConfig={setConfig} themes={themes} />

      <div className="actions">
        <Button type="submit" className="bouton">
          Enregistrer l'apparence
        </Button>
      </div>
      {retour ? (
        <p className={`message ${retour.erreur ? "erreur" : "succes"}`} role="status">
          {retour.texte}
        </p>
      ) : null}

      <section aria-labelledby="titre-credits" className="petit attenue credits">
        <h2 id="titre-credits">Polices embarquées</h2>
        <ul>
          <li>Luciole © Laurent Bourcellier et Jonathan Perez, licence CC BY 4.0.</li>
          <li>Atkinson Hyperlegible © Braille Institute of America, licence SIL OFL 1.1.</li>
          <li>OpenDyslexic © Abbie Gonzalez, licence SIL OFL 1.1.</li>
        </ul>
      </section>
    </Form>
  );
}
