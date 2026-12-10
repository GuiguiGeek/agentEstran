// Réglages d'adaptation (EF-THM-07) : thème, police, taille, contraste, mouvement. Partagés par
// la page « Apparence » et le premier écran de l'assistant (EF-THM-11).

import {
  Label,
  Slider,
  SliderOutput,
  SliderThumb,
  SliderTrack,
  Switch,
} from "react-aria-components";
import type { ConfigInterface, Theme } from "../api";
import { Choix, Liste } from "./Champs";

export function ReglagesAdaptation({
  config,
  setConfig,
  themes,
  prefixe = "",
}: {
  config: ConfigInterface;
  setConfig: (config: ConfigInterface) => void;
  themes: Theme[];
  /** Préfixe des identifiants de titres, si le composant apparaît deux fois. */
  prefixe?: string;
}) {
  const r = config.reglages;
  const modifier = (champs: Partial<ConfigInterface["reglages"]>) =>
    setConfig({ ...config, reglages: { ...r, ...champs } });

  return (
    <>
      <section aria-labelledby={`${prefixe}titre-theme`} className="carte-surface">
        <h2 id={`${prefixe}titre-theme`}>Thème</h2>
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
          <Label elementType="span">Mode sombre atténué (moins éblouissant, remplace les couleurs du thème)</Label>
        </Switch>
      </section>

      <section aria-labelledby={`${prefixe}titre-lecture`} className="carte-surface">
        <h2 id={`${prefixe}titre-lecture`}>Lecture</h2>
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

      <section aria-labelledby={`${prefixe}titre-confort`} className="carte-surface">
        <h2 id={`${prefixe}titre-confort`}>Contraste et mouvement</h2>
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

    </>
  );
}
