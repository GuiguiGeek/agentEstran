// Saisie d'un horaire en clair : jours cochés + heure, traduits en cron (refonte des
// formulaires). Une expression qui n'a pas cette forme se modifie en cron brut ; l'utilisateur
// peut aussi passer lui-même au cron. Groupe nommé, boutons à bascule (RGAA 11.5, 7.1).

import { useEffect, useId, useState } from "react";
import { Button, FieldError, Input, Label, Text, TextField, ToggleButton } from "react-aria-components";
import { JOURS, decrireCron, ecrireCron, lireCron } from "../presentation/horaire";
import type { HoraireSimple, Jour } from "../presentation/horaire";

const DEFAUT: HoraireSimple = { jours: ["mon", "tue", "wed", "thu", "fri"], heure: 8, minute: 0 };

export function SaisieHoraire(props: {
  /** Expression cron courante (vide : horaire par défaut proposé). */
  valeur: string;
  onChange: (cron: string) => void;
  fuseau?: string | null;
  erreur?: string;
  label?: string;
}) {
  const simple = props.valeur ? lireCron(props.valeur) : DEFAUT;
  const [brut, setBrut] = useState(simple === null);
  const idJours = useId();
  const courant = simple ?? DEFAUT;
  const changer = (h: HoraireSimple) => props.onChange(ecrireCron(h));
  const resume = props.valeur ? decrireCron(props.valeur, props.fuseau) : "";
  // Nouvel horaire : l'horaire proposé est aussi la valeur enregistrée.
  useEffect(() => {
    if (!props.valeur) props.onChange(ecrireCron(DEFAUT));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (brut || simple === null) {
    return (
      <div className="saisie-horaire">
        <TextField
          className="champ"
          value={props.valeur}
          onChange={props.onChange}
          isInvalid={props.erreur !== undefined}
          validationBehavior="aria"
        >
          <Label>{props.label ?? "Horaire"} (expression cron)</Label>
          <Input spellCheck={false} className="police-code" />
          <Text slot="description">
            Minute, heure, jour du mois, mois, jour de la semaine. Exemple : « 0 8 * * mon-fri ».
            {resume ? ` Lu : ${resume}.` : ""}
          </Text>
          <FieldError className="champ-erreur">{props.erreur}</FieldError>
        </TextField>
        {lireCron(props.valeur || ecrireCron(DEFAUT)) ? (
          <Button className="bouton lien-bouton" onPress={() => setBrut(false)}>
            Choisir les jours et l'heure à la place
          </Button>
        ) : null}
      </div>
    );
  }

  const basculer = (j: Jour, actif: boolean) => {
    const jours = actif ? [...courant.jours, j] : courant.jours.filter((x) => x !== j);
    if (jours.length) changer({ ...courant, jours: JOURS.map((x) => x.id).filter((x) => jours.includes(x)) });
  };
  const heure = `${String(courant.heure).padStart(2, "0")}:${String(courant.minute).padStart(2, "0")}`;

  return (
    <div className="saisie-horaire">
      <div className="grille-12">
        <div className="col-7 champ" role="group" aria-labelledby={idJours}>
          <span id={idJours} className="legende">
            {props.label ? `${props.label} : jours` : "Jours"}
          </span>
          <div className="pastilles">
            {JOURS.map((j) => (
              <ToggleButton
                key={j.id}
                className="pastille-choix"
                aria-label={j.long}
                isSelected={courant.jours.includes(j.id)}
                onChange={(actif) => basculer(j.id, actif)}
              >
                <span aria-hidden="true">{j.court}</span>
              </ToggleButton>
            ))}
          </div>
        </div>
        <div className="col-3">
        <TextField
          className="champ"
          value={heure}
          onChange={(t) => {
            const m = /^(\d{1,2}):(\d{2})$/.exec(t);
            if (m) changer({ ...courant, heure: Math.min(23, Number(m[1])), minute: Math.min(59, Number(m[2])) });
          }}
        >
          <Label>Heure</Label>
          <Input type="time" step={60} />
        </TextField>
        </div>
      </div>
      <p className="resume-clair" aria-live="polite">
        {resume}.{" "}
        <Button className="bouton lien-bouton" onPress={() => setBrut(true)}>
          Écrire une expression cron
        </Button>
      </p>
      {props.erreur ? <p className="champ-erreur">{props.erreur}</p> : null}
    </div>
  );
}
