// Apparence : thème, police de lisibilité et principaux réglages d'adaptation (EF-THM-07).

import { useEffect, useState } from "react";
import { Button, Form, Group, Input, Label, NumberField, Text } from "react-aria-components";
import { api } from "../api";
import type { Actualisation, ConfigInterface, Theme } from "../api";
import { ReglagesAdaptation } from "../composants/ReglagesAdaptation";
import { ReglagesVoix } from "../composants/ReglagesVoix";
import { useDirect } from "../direct";
import { rechargerTheme } from "../theme";
import { FREQUENCES_DEFAUT, publierFrequences } from "../frequences";
import { publierReglagesVoix } from "../voix";
import { MessageErreur } from "../composants/Erreur";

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
    return retour ? <MessageErreur message={retour.texte} /> : <p>Chargement…</p>;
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
            if (config.actualisation) publierFrequences(config.actualisation);
            if (config.voix) publierReglagesVoix(config.voix);
            setRetour({ texte: "Apparence enregistrée et appliquée.", erreur: false });
            annoncer("Apparence enregistrée et appliquée.");
          })
          .catch((err: Error) => setRetour({ texte: err.message, erreur: true }));
      }}
    >
      <ReglagesAdaptation config={config} setConfig={setConfig} themes={themes} />

      <ReglagesActualisation
        valeurs={config.actualisation ?? FREQUENCES_DEFAUT}
        onChange={(actualisation) => setConfig({ ...config, actualisation })}
      />

      <ReglagesVoix valeurs={config.voix} onChange={(voix) => setConfig({ ...config, voix })} />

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

const CHAMPS_ACTUALISATION: { cle: keyof Actualisation; libelle: string; min: number }[] = [
  { cle: "flux_s", libelle: "Nouveautés en direct (état, journal, kanban, alertes)", min: 0.2 },
  { cle: "tableau_de_bord_s", libelle: "Tableau de bord", min: 2 },
  { cle: "agents_s", libelle: "Agents et approbations", min: 2 },
  { cle: "machine_s", libelle: "Machine", min: 2 },
  { cle: "planification_s", libelle: "Tâches planifiées", min: 2 },
  { cle: "observation_s", libelle: "Observation", min: 2 },
];

/** Fréquences d'actualisation de l'interface (interface.yaml, ADR 0053). */
function ReglagesActualisation({
  valeurs,
  onChange,
}: {
  valeurs: Actualisation;
  onChange: (v: Actualisation) => void;
}) {
  return (
    <section aria-labelledby="titre-actualisation" className="carte-surface">
      <h2 id="titre-actualisation">Actualisation</h2>
      <p className="petit attenue">
        Toutes les combien de secondes l'interface relit les données. Des valeurs plus grandes
        allègent le cœur (utile sur un Raspberry Pi) ; elles s'appliquent après l'enregistrement.
      </p>
      <div className="grille-actualisation">
        {CHAMPS_ACTUALISATION.map((c) => (
          <NumberField
            key={c.cle}
            className="champ"
            minValue={c.min}
            maxValue={c.cle === "flux_s" ? 10 : 3600}
            step={c.cle === "flux_s" ? 0.5 : 1}
            value={valeurs[c.cle]}
            onChange={(v) => onChange({ ...valeurs, [c.cle]: Number.isNaN(v) ? FREQUENCES_DEFAUT[c.cle] : v })}
            formatOptions={{ maximumFractionDigits: 1 }}
          >
            <Label>{c.libelle}</Label>
            <Group className="groupe-nombre">
              <Button slot="decrement" className="bouton secondaire" aria-label="Diminuer">
                −
              </Button>
              <Input />
              <Button slot="increment" className="bouton secondaire" aria-label="Augmenter">
                +
              </Button>
            </Group>
            <Text slot="description">en secondes</Text>
          </NumberField>
        ))}
      </div>
    </section>
  );
}
