// Apparence : thème, police de lisibilité et principaux réglages d'adaptation (EF-THM-07).

import { useEffect, useState } from "react";
import {
  Button,
  Form,
  Label,
  Slider,
  SliderOutput,
  SliderThumb,
  SliderTrack,
  Switch,
} from "react-aria-components";
import { api } from "../api";
import type { ConfigInterface, Theme } from "../api";
import { Choix, Liste } from "../composants/Champs";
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

  const r = config.reglages;
  const modifier = (champs: Partial<ConfigInterface["reglages"]>) =>
    setConfig({ ...config, reglages: { ...r, ...champs } });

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
      <section aria-labelledby="titre-theme" className="carte-surface">
        <h2 id="titre-theme">Thème</h2>
        <Liste
          label="Thème de l'interface"
          options={[
            { id: "systeme", libelle: "Suivre le système (clair ou sombre)" },
            ...themes.map((t) => ({ id: t.id, libelle: t.nom })),
          ]}
          valeur={config.theme}
          onChange={(theme) => setConfig({ ...config, theme })}
          aide={themes.find((t) => t.id === config.theme)?.description}
        />
        <Switch
          className="interrupteur"
          isSelected={r.decorations}
          onChange={(decorations) => modifier({ decorations })}
        >
          <span className="interrupteur-piste" aria-hidden="true">
            <span className="interrupteur-curseur" />
          </span>
          <Label elementType="span">Fonds et ornements décoratifs du thème</Label>
        </Switch>
        <Switch
          className="interrupteur"
          isSelected={r.sombre_attenue}
          onChange={(sombre_attenue) => modifier({ sombre_attenue })}
        >
          <span className="interrupteur-piste" aria-hidden="true">
            <span className="interrupteur-curseur" />
          </span>
          <Label elementType="span">Mode sombre atténué (moins éblouissant)</Label>
        </Switch>
      </section>

      <section aria-labelledby="titre-lecture" className="carte-surface">
        <h2 id="titre-lecture">Lecture</h2>
        <Choix
          label="Police"
          valeur={r.police}
          onChange={(police) => modifier({ police: police as typeof r.police })}
          options={[
            { id: "theme", libelle: "Police du thème" },
            {
              id: "lisibilite",
              libelle: "Lisibilité (basse vision)",
              aide: "Luciole si elle est installée, sinon Atkinson Hyperlegible.",
            },
            {
              id: "dyslexie",
              libelle: "Dyslexie",
              aide: "OpenDyslexic.",
            },
          ]}
        />
        <Slider
          className="champ curseur"
          minValue={100}
          maxValue={200}
          step={10}
          value={r.taille_texte}
          onChange={(taille_texte) => modifier({ taille_texte })}
        >
          <div className="curseur-entete">
            <Label>Taille du texte</Label>
            <SliderOutput>{({ state }) => `${state.getThumbValue(0)} %`}</SliderOutput>
          </div>
          <SliderTrack className="curseur-piste">
            <SliderThumb className="curseur-poignee" />
          </SliderTrack>
        </Slider>
      </section>

      <section aria-labelledby="titre-confort" className="carte-surface">
        <h2 id="titre-confort">Contraste et mouvement</h2>
        <Choix
          label="Contraste"
          valeur={r.contraste}
          onChange={(contraste) => modifier({ contraste: contraste as typeof r.contraste })}
          options={[
            { id: "systeme", libelle: "Suivre le système" },
            { id: "normal", libelle: "Normal" },
            { id: "eleve", libelle: "Élevé" },
          ]}
        />
        <Choix
          label="Animations"
          valeur={r.animations}
          onChange={(animations) => modifier({ animations: animations as typeof r.animations })}
          options={[
            { id: "systeme", libelle: "Suivre le système" },
            { id: "reduites", libelle: "Réduites" },
            { id: "normales", libelle: "Normales" },
          ]}
        />
      </section>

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
