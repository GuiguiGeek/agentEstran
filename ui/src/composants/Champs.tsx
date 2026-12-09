// Champs de formulaire bâtis sur React Aria (ET-ACC-01) : étiquette, aide et erreur reliées.

import {
  Button,
  FieldError,
  Input,
  Label,
  ListBox,
  ListBoxItem,
  Popover,
  Radio,
  RadioGroup,
  Select,
  SelectValue,
  Text,
  TextArea,
  TextField,
} from "react-aria-components";
import type { Key } from "react-aria-components";

type Option = { id: string; libelle: string };

export function ChampTexte(props: {
  label: string;
  name?: string;
  valeur: string;
  onChange: (v: string) => void;
  aide?: string;
  requis?: boolean;
  multiligne?: boolean;
  autoFocus?: boolean;
  /** Saisie masquée (jeton, clé) : jamais remplie automatiquement par le navigateur. */
  secret?: boolean;
}) {
  return (
    <TextField
      className="champ"
      type={props.secret ? "password" : "text"}
      name={props.name}
      value={props.valeur}
      onChange={props.onChange}
      isRequired={props.requis}
      autoFocus={props.autoFocus}
      validationBehavior="native"
    >
      <Label>
        {props.label}
        {props.requis ? <span aria-hidden="true"> *</span> : null}
      </Label>
      {props.multiligne ? (
        <TextArea rows={4} />
      ) : (
        <Input autoComplete={props.secret ? "off" : undefined} spellCheck={props.secret ? false : undefined} />
      )}
      {props.aide ? <Text slot="description">{props.aide}</Text> : null}
      <FieldError className="champ-erreur" />
    </TextField>
  );
}

export function Liste(props: {
  label: string;
  options: Option[];
  valeur: string;
  onChange: (v: string) => void;
  aide?: string;
}) {
  return (
    <Select
      className="champ"
      selectedKey={props.valeur}
      onSelectionChange={(cle: Key | null) => {
        if (cle !== null) props.onChange(String(cle));
      }}
    >
      <Label>{props.label}</Label>
      <Button className="bouton secondaire liste-bouton">
        <SelectValue />
        <span aria-hidden="true" className="chevron">
          ▾
        </span>
      </Button>
      {props.aide ? <Text slot="description">{props.aide}</Text> : null}
      <Popover className="surcouche">
        <ListBox className="liste-options" items={props.options}>
          {(o) => (
            <ListBoxItem className="option" id={o.id} textValue={o.libelle}>
              {o.libelle}
            </ListBoxItem>
          )}
        </ListBox>
      </Popover>
    </Select>
  );
}

export function Choix(props: {
  label: string;
  options: (Option & { aide?: string })[];
  valeur: string;
  onChange: (v: string) => void;
}) {
  return (
    <RadioGroup className="champ groupe-choix" value={props.valeur} onChange={props.onChange}>
      <Label className="legende">{props.label}</Label>
      {props.options.map((o) => (
        <Radio key={o.id} value={o.id} className="choix">
          <span className="choix-pastille" aria-hidden="true" />
          <span>
            <span>{o.libelle}</span>
            {o.aide ? <span className="attenue petit bloc">{o.aide}</span> : null}
          </span>
        </Radio>
      ))}
    </RadioGroup>
  );
}
