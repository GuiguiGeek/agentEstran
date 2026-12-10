// Formulaire dessiné à partir du schéma JSON d'un fichier de configuration (EF-GUI-03).
// Chaque champ porte son aide (commentaires du fichier ou du code) et l'erreur que le serveur
// renvoie pour son chemin : la validation est faite par le modèle Pydantic lui-même, en direct.

import { Button, Checkbox, FieldError, Input, Label, Text, TextArea, TextField } from "react-aria-components";
import { useId, useState } from "react";
import { Liste } from "./Champs";

export type Schema = {
  type?: string | string[];
  properties?: Record<string, Schema>;
  additionalProperties?: boolean | Schema;
  items?: Schema;
  anyOf?: Schema[];
  oneOf?: Schema[];
  allOf?: Schema[];
  $ref?: string;
  $defs?: Record<string, Schema>;
  enum?: unknown[];
  const?: unknown;
  default?: unknown;
  description?: string;
  title?: string;
  required?: string[];
  minimum?: number;
  maximum?: number;
};

export type Erreur = { chemin: (string | number)[]; message: string };
type Chemin = (string | number)[];
type Valeur = unknown;

type Contexte = {
  racine: Schema;
  aides: Record<string, string>;
  erreurs: Map<string, string[]>;
  modifier: (chemin: Chemin, valeur: Valeur) => void;
};

export function cleChemin(chemin: Chemin): string {
  return chemin.join(".");
}

function resoudre(s: Schema, racine: Schema): Schema {
  let courant = s;
  for (let i = 0; i < 10 && courant.$ref; i++) {
    const nom = courant.$ref.split("/").pop() ?? "";
    const { $ref: _ignore, ...reste } = courant;
    courant = { ...(racine.$defs?.[nom] ?? {}), ...reste };
  }
  const seul = courant.allOf?.length === 1 ? courant.allOf[0] : undefined;
  if (seul) return resoudre({ ...seul, description: courant.description }, racine);
  return courant;
}

/** Retire « null » d'une union : le champ devient facultatif. */
function normaliser(s: Schema, racine: Schema): { schema: Schema; nullable: boolean } {
  const r = resoudre(s, racine);
  const variantes = r.anyOf ?? r.oneOf;
  if (variantes) {
    const nonNulles = variantes.filter((v) => resoudre(v, racine).type !== "null");
    if (nonNulles.length === 1) {
      const interne = resoudre(nonNulles[0]!, racine);
      return {
        schema: { ...interne, description: r.description ?? interne.description, default: r.default },
        nullable: nonNulles.length < variantes.length,
      };
    }
    return { schema: r, nullable: nonNulles.length < variantes.length };
  }
  if (Array.isArray(r.type)) {
    const types = r.type.filter((t) => t !== "null");
    return { schema: { ...r, type: types.length === 1 ? types[0] : types }, nullable: types.length < r.type.length };
  }
  return { schema: r, nullable: false };
}

function libelle(cle: string): string {
  const texte = cle.replace(/_/g, " ");
  return texte.charAt(0).toUpperCase() + texte.slice(1);
}

function texteDefaut(v: unknown): string {
  if (v === undefined) return "";
  if (v === null) return "aucun";
  if (typeof v === "boolean") return v ? "oui" : "non";
  return typeof v === "string" ? v : JSON.stringify(v);
}

function aideDe(ctx: Contexte, chemin: Chemin, schema: Schema, valeur: Valeur): string {
  const morceaux = [ctx.aides[cleChemin(chemin)] ?? schema.description ?? ""];
  if (valeur === undefined && schema.default !== undefined) morceaux.push(`Par défaut : ${texteDefaut(schema.default)}.`);
  morceaux.push(`Clé : ${chemin.filter((p) => typeof p === "string").at(-1) ?? ""}.`);
  return morceaux.filter(Boolean).join(" ");
}

export function FormulaireSchema(props: {
  schema: Schema;
  valeur: Record<string, Valeur>;
  aides: Record<string, string>;
  erreurs: Erreur[];
  onChange: (valeur: Record<string, Valeur>) => void;
}) {
  const erreurs = new Map<string, string[]>();
  for (const e of props.erreurs) {
    const cle = cleChemin(e.chemin);
    erreurs.set(cle, [...(erreurs.get(cle) ?? []), e.message]);
  }
  const ctx: Contexte = {
    racine: props.schema,
    aides: props.aides,
    erreurs,
    modifier: (chemin, valeur) => props.onChange(remplacer(props.valeur, chemin, valeur) as Record<string, Valeur>),
  };
  return <Proprietes ctx={ctx} schema={props.schema} valeur={props.valeur} chemin={[]} profondeur={0} />;
}

function remplacer(racine: Valeur, chemin: Chemin, valeur: Valeur): Valeur {
  if (chemin.length === 0) return valeur;
  const [tete, ...reste] = chemin;
  if (tete === undefined) return valeur;
  if (typeof tete === "number") {
    const liste = Array.isArray(racine) ? [...racine] : [];
    liste[tete] = remplacer(liste[tete], reste, valeur);
    return liste;
  }
  const objet = { ...((racine as Record<string, Valeur>) ?? {}) };
  const nouvelle = remplacer(objet[tete], reste, valeur);
  if (nouvelle === undefined) delete objet[tete];
  else objet[tete] = nouvelle;
  return objet;
}

function Erreurs({ ctx, chemin }: { ctx: Contexte; chemin: Chemin }) {
  const messages = ctx.erreurs.get(cleChemin(chemin));
  return messages ? (
    <p className="champ-erreur">
      {messages.join(" ; ")}
    </p>
  ) : null;
}

function Proprietes(props: { ctx: Contexte; schema: Schema; valeur: Valeur; chemin: Chemin; profondeur: number }) {
  const { ctx, schema, chemin } = props;
  const objet = (props.valeur && typeof props.valeur === "object" ? props.valeur : {}) as Record<string, Valeur>;
  const proprietes = Object.entries(schema.properties ?? {});
  const supplementaires = typeof schema.additionalProperties === "object" ? schema.additionalProperties : null;
  return (
    <>
      <Erreurs ctx={ctx} chemin={chemin} />
      {proprietes.map(([cle, sous]) => (
        <Champ
          key={cle}
          ctx={ctx}
          cle={cle}
          schema={sous}
          valeur={objet[cle]}
          chemin={[...chemin, cle]}
          profondeur={props.profondeur}
          requis={schema.required?.includes(cle) ?? false}
        />
      ))}
      {supplementaires ? (
        <Dictionnaire ctx={ctx} schema={supplementaires} objet={objet} connues={new Set(proprietes.map(([c]) => c))} chemin={chemin} profondeur={props.profondeur} />
      ) : null}
    </>
  );
}

function Dictionnaire(props: {
  ctx: Contexte;
  schema: Schema;
  objet: Record<string, Valeur>;
  connues: Set<string>;
  chemin: Chemin;
  profondeur: number;
}) {
  const { ctx, chemin } = props;
  const [nouvelle, setNouvelle] = useState("");
  const cles = Object.keys(props.objet).filter((c) => !props.connues.has(c));
  const nom = cleChemin(chemin) || "racine";
  return (
    <div className="groupe-config">
      {cles.map((cle) => (
        <div key={cle} className="entree-dictionnaire">
          <Champ ctx={ctx} cle={cle} schema={props.schema} valeur={props.objet[cle]} chemin={[...chemin, cle]} profondeur={props.profondeur} requis={false} />
          <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier([...chemin, cle], undefined)}>
            Retirer « {cle} »
          </Button>
        </div>
      ))}
      <div className="barre-outils">
        <TextField className="champ" value={nouvelle} onChange={setNouvelle}>
          <Label>Nouvelle entrée{chemin.length ? ` dans ${libelle(String(chemin.at(-1)))}` : ""}</Label>
          <Input />
        </TextField>
        <Button
          className="bouton secondaire"
          isDisabled={!nouvelle.trim() || nouvelle.trim() in props.objet}
          aria-label={`Ajouter l'entrée dans ${nom}`}
          onPress={() => {
            const { schema } = normaliser(props.schema, ctx.racine);
            const vide = schema.type === "object" ? {} : schema.type === "array" ? [] : (schema.default ?? "");
            ctx.modifier([...chemin, nouvelle.trim()], vide);
            setNouvelle("");
          }}
        >
          Ajouter
        </Button>
      </div>
    </div>
  );
}

function Champ(props: {
  ctx: Contexte;
  cle: string;
  schema: Schema;
  valeur: Valeur;
  chemin: Chemin;
  profondeur: number;
  requis: boolean;
}) {
  const { ctx, chemin, valeur } = props;
  const { schema, nullable } = normaliser(props.schema, ctx.racine);
  const titre = libelle(props.cle);
  const aide = aideDe(ctx, chemin, schema, valeur);
  const messages = ctx.erreurs.get(cleChemin(chemin));
  const type = schema.type;
  // Regroupement nommé par son résumé (RGAA 11.5, 11.6).
  const idGroupe = useId();

  if (type === "object" || schema.properties || (typeof schema.additionalProperties === "object" && !type)) {
    return (
      <details
        className="groupe-config"
        open={props.profondeur < 1 || messages !== undefined}
        role="group"
        aria-labelledby={idGroupe}
      >
        <summary id={idGroupe}>{titre}</summary>
        <p className="petit attenue">{aide}</p>
        {valeur === undefined || valeur === null ? (
          <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier(chemin, {})}>
            Définir {titre.toLowerCase()}
          </Button>
        ) : (
          <>
            <Proprietes ctx={ctx} schema={schema} valeur={valeur} chemin={chemin} profondeur={props.profondeur + 1} />
            {nullable || !props.requis ? (
              <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier(chemin, undefined)}>
                Revenir au défaut pour {titre.toLowerCase()}
              </Button>
            ) : null}
          </>
        )}
      </details>
    );
  }

  if (schema.enum) {
    const options = schema.enum.map((v) => ({ id: String(v), libelle: String(v) }));
    const vide = { id: "__defaut__", libelle: `(défaut${schema.default !== undefined ? ` : ${texteDefaut(schema.default)}` : ""})` };
    return (
      <div className="champ-config">
        <Liste
          label={titre}
          options={[vide, ...options]}
          valeur={valeur === undefined || valeur === null ? "__defaut__" : String(valeur)}
          onChange={(v) => ctx.modifier(chemin, v === "__defaut__" ? undefined : schema.enum!.find((e) => String(e) === v))}
          aide={aide}
        />
        <Erreurs ctx={ctx} chemin={chemin} />
      </div>
    );
  }

  if (type === "boolean") {
    return (
      <div className="champ-config">
        <Checkbox
          className="case"
          isSelected={valeur === undefined ? schema.default === true : valeur === true}
          onChange={(v) => ctx.modifier(chemin, v)}
          aria-describedby={undefined}
        >
          <span className="case-boite" aria-hidden="true" />
          <span>{titre}</span>
        </Checkbox>
        <p className="petit attenue">{aide}</p>
        <Erreurs ctx={ctx} chemin={chemin} />
      </div>
    );
  }

  if (type === "array") {
    const items = normaliser(schema.items ?? {}, ctx.racine).schema;
    if (items.type === "object" || items.properties) {
      const liste = Array.isArray(valeur) ? valeur : [];
      return (
        <details
          className="groupe-config"
          open={props.profondeur < 1 || messages !== undefined}
          role="group"
          aria-labelledby={idGroupe}
        >
          <summary id={idGroupe}>
            {titre} ({liste.length})
          </summary>
          <p className="petit attenue">{aide}</p>
          <Erreurs ctx={ctx} chemin={chemin} />
          <ol className="liste-config">
            {liste.map((element, i) => (
              <li key={i}>
                <fieldset className="groupe-config">
                  <legend>
                    {titre} n° {i + 1}
                    {element && typeof element === "object" && "nom" in element ? ` : ${String((element as { nom: unknown }).nom)}` : ""}
                  </legend>
                  <Proprietes ctx={ctx} schema={items} valeur={element} chemin={[...chemin, i]} profondeur={props.profondeur + 1} />
                  <Button
                    className="bouton secondaire petit-bouton"
                    onPress={() => ctx.modifier(chemin, liste.filter((_, j) => j !== i))}
                  >
                    Retirer {titre.toLowerCase()} n° {i + 1}
                  </Button>
                </fieldset>
              </li>
            ))}
          </ol>
          <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier(chemin, [...liste, {}])}>
            Ajouter dans {titre.toLowerCase()}
          </Button>
        </details>
      );
    }
    if (items.type === "string" || items.type === "number" || items.type === "integer") {
      const lignes = Array.isArray(valeur) ? valeur.map(String).join("\n") : "";
      return (
        <ChampLibre
          titre={titre}
          aide={`${aide} Une valeur par ligne.`}
          messages={messages}
          multiligne
          valeur={lignes}
          onChange={(t) => {
            const elements = t.split("\n").filter((x) => x.trim() !== "");
            ctx.modifier(
              chemin,
              items.type === "string" ? elements : elements.map((x) => (Number.isNaN(Number(x)) ? x : Number(x))),
            );
          }}
        />
      );
    }
  }

  if (type === "integer" || type === "number") {
    return (
      <ChampLibre
        titre={titre}
        aide={aide}
        messages={messages}
        numerique
        valeur={valeur === undefined || valeur === null ? "" : String(valeur)}
        onChange={(t) => {
          const propre = t.trim().replace(",", ".");
          if (!propre) ctx.modifier(chemin, nullable && valeur === null ? null : undefined);
          else ctx.modifier(chemin, Number.isNaN(Number(propre)) ? t : Number(propre));
        }}
      />
    );
  }

  if (type === "string") {
    const long = typeof valeur === "string" && (valeur.includes("\n") || valeur.length > 80);
    return (
      <ChampLibre
        titre={titre}
        aide={aide}
        messages={messages}
        multiligne={long}
        autoComplete={AUTOCOMPLETION[props.cle]}
        valeur={typeof valeur === "string" ? valeur : ""}
        onChange={(t) => ctx.modifier(chemin, t === "" ? (nullable ? null : undefined) : t)}
      />
    );
  }

  // Union ou forme libre : saisie en JSON.
  return <ChampJson ctx={ctx} titre={titre} aide={aide} messages={messages} valeur={valeur} chemin={chemin} />;
}

// Données propres à l'utilisateur : finalité du champ pour le navigateur (RGAA 11.13).
const AUTOCOMPLETION: Record<string, string> = { utilisateur: "username", adresse: "email" };

function ChampLibre(props: {
  titre: string;
  aide: string;
  messages: string[] | undefined;
  valeur: string;
  onChange: (t: string) => void;
  multiligne?: boolean;
  numerique?: boolean;
  autoComplete?: string;
}) {
  return (
    <TextField
      className="champ"
      value={props.valeur}
      onChange={props.onChange}
      isInvalid={props.messages !== undefined}
      validationBehavior="aria"
    >
      <Label>{props.titre}</Label>
      {props.multiligne ? <TextArea rows={4} /> : <Input inputMode={props.numerique ? "decimal" : undefined} autoComplete={props.autoComplete} />}
      <Text slot="description">{props.aide}</Text>
      <FieldError className="champ-erreur">{props.messages?.join(" ; ")}</FieldError>
    </TextField>
  );
}

function ChampJson(props: {
  ctx: Contexte;
  titre: string;
  aide: string;
  messages: string[] | undefined;
  valeur: Valeur;
  chemin: Chemin;
}) {
  const [texte, setTexte] = useState(props.valeur === undefined ? "" : JSON.stringify(props.valeur, null, 2));
  const [illisible, setIllisible] = useState(false);
  const messages = illisible ? ["JSON illisible : vérifiez guillemets et virgules"] : props.messages;
  return (
    <ChampLibre
      titre={props.titre}
      aide={`${props.aide} Saisie en JSON (texte entre guillemets, listes entre crochets).`}
      messages={messages}
      multiligne
      valeur={texte}
      onChange={(t) => {
        setTexte(t);
        if (!t.trim()) {
          setIllisible(false);
          props.ctx.modifier(props.chemin, undefined);
          return;
        }
        try {
          props.ctx.modifier(props.chemin, JSON.parse(t));
          setIllisible(false);
        } catch {
          setIllisible(true);
        }
      }}
    />
  );
}
