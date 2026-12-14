// Formulaire dessiné à partir du schéma JSON d'un fichier de configuration (EF-GUI-03), mis en
// page par sa présentation (ADR 0063) : l'essentiel d'abord, dans une grille où chaque champ a
// la largeur de son contenu ; le reste dans un seul volet « Réglages avancés » replié, avec la
// valeur par défaut en clair ; les collections (tâches, modèles, agents) en liste + fiche.
// La validation reste celle du modèle Pydantic, en direct, avec l'erreur sous chaque champ.

import {
  Button,
  Checkbox,
  ComboBox,
  ListBox,
  ListBoxItem,
  Popover,
  FieldError,
  Input,
  Label,
  Radio,
  RadioGroup,
  Text,
  TextArea,
  TextField,
  ToggleButton,
} from "react-aria-components";
import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Etiquettes, Liste } from "./Champs";
import { SaisieHoraire } from "./Horaire";
import { chercher, dans, presentationDe } from "../presentation/configuration";
import type { Largeur, ListeInstallation, PresentationFichier } from "../presentation/configuration";

export type Listes = Partial<Record<ListeInstallation, string[]>>;
import { libelleDe, nettoyerAide, texteValeur } from "../presentation/libelles";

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
  pres: PresentationFichier;
  listes: Listes;
  /** Valeur lue au chargement : un réglage présent dans le fichier reste à sa place. */
  initial: Valeur;
  courante: Valeur;
  modifier: (chemin: Chemin, valeur: Valeur) => void;
};

/** Position d'un champ : chemin réel et motif (« declencheurs.*.carte »). */
type Lieu = { chemin: Chemin; motif: string };

export function cleChemin(chemin: Chemin): string {
  return chemin.join(".");
}

function sous(lieu: Lieu, cle: string | number, etoile = false): Lieu {
  const part = etoile || typeof cle === "number" ? "*" : cle;
  return { chemin: [...lieu.chemin, cle], motif: lieu.motif ? `${lieu.motif}.${part}` : part };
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

function lire(racine: Valeur, chemin: Chemin): Valeur {
  let v = racine;
  for (const p of chemin) {
    if (v === null || typeof v !== "object") return undefined;
    v = (v as Record<string | number, Valeur>)[p];
  }
  return v;
}

function estObjet(s: Schema): boolean {
  return s.type === "object" || s.properties !== undefined || (typeof s.additionalProperties === "object" && !s.type);
}

function itemsDe(s: Schema, racine: Schema): Schema | null {
  return s.type === "array" ? normaliser(s.items ?? {}, racine).schema : null;
}

function titreDe(ctx: Contexte, lieu: Lieu, cle: string | number): string {
  return chercher(ctx.pres.libelles, lieu.motif) ?? libelleDe(String(cle));
}

function aideDe(ctx: Contexte, lieu: Lieu, schema: Schema, valeur: Valeur): string {
  const propre = chercher(ctx.pres.aides, lieu.motif);
  const morceaux = [propre ?? nettoyerAide(ctx.aides[cleChemin(lieu.chemin)] ?? schema.description)];
  if (valeur === undefined && schema.default !== undefined && !estObjet(schema)) {
    morceaux.push(`Par défaut : ${libelleOption(ctx, lieu, schema.default)}.`);
  }
  return morceaux.filter(Boolean).join(" ");
}

function libelleOption(ctx: Contexte, lieu: Lieu, v: unknown): string {
  const table = chercher(ctx.pres.options, lieu.motif);
  return table?.[String(v)] ?? texteValeur(v);
}

export function FormulaireSchema(props: {
  schema: Schema;
  valeur: Record<string, Valeur>;
  aides: Record<string, string>;
  erreurs: Erreur[];
  onChange: (valeur: Record<string, Valeur>) => void;
  /** Nom du fichier (planification, modeles…) : choisit sa présentation. */
  nom?: string;
  /** Valeur au chargement ; la valeur courante par défaut. */
  initial?: Record<string, Valeur>;
  /** Agents, projets, modèles et niveaux de l'installation, proposés dans les champs. */
  listes?: Listes;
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
    pres: presentationDe(props.nom ?? ""),
    listes: props.listes ?? {},
    initial: props.initial ?? props.valeur,
    courante: props.valeur,
    modifier: (chemin, valeur) => props.onChange(remplacer(props.valeur, chemin, valeur) as Record<string, Valeur>),
  };
  return <Proprietes ctx={ctx} schema={props.schema} valeur={props.valeur} lieu={{ chemin: [], motif: "" }} profondeur={0} />;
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
  return messages ? <p className="champ-erreur">{messages.join(" ; ")}</p> : null;
}

/** Erreurs sous un chemin : un volet replié qui en contient s'ouvre. */
function aDesErreurs(ctx: Contexte, chemin: Chemin): boolean {
  const debut = cleChemin(chemin);
  for (const cle of ctx.erreurs.keys()) if (cle === debut || cle.startsWith(`${debut}.`)) return true;
  return false;
}

type Entree = { cle: string; schema: Schema; lieu: Lieu; requis: boolean };

function entreesVisibles(ctx: Contexte, schema: Schema, objet: Record<string, Valeur>, lieu: Lieu): Entree[] {
  let cles = Object.keys(schema.properties ?? {});
  const ordre = lieu.motif ? chercher(ctx.pres.ordre, lieu.motif) : ctx.pres.ordre?.[""];
  if (ordre) cles = [...ordre.filter((c) => cles.includes(c)), ...cles.filter((c) => !ordre.includes(c))];
  const selon = lieu.motif ? chercher(ctx.pres.selon, lieu.motif) : undefined;
  const conditionnels = selon ? new Set(Object.values(selon.visibles).flat()) : null;
  const visibles = selon ? new Set(selon.visibles[String(objet[selon.champ] ?? "")] ?? []) : null;
  return cles
    .map((cle) => ({ cle, schema: schema.properties![cle]!, lieu: sous(lieu, cle), requis: schema.required?.includes(cle) ?? false }))
    .filter((e) => !dans(ctx.pres.masques, e.lieu.motif))
    .filter((e) => !conditionnels?.has(e.cle) || visibles!.has(e.cle));
}

function estAvance(ctx: Contexte, e: Entree, profondeur: number): boolean {
  if (dans(ctx.pres.avances, e.lieu.motif)) return true;
  if (dans(ctx.pres.essentiels, e.lieu.motif)) return false;
  if (profondeur === 0 && (ctx.pres.collections || ctx.pres.premierNiveau)) {
    return !(ctx.pres.premierNiveau ?? []).includes(e.cle);
  }
  if (e.requis) return false;
  return lire(ctx.initial, e.lieu.chemin) === undefined;
}

function Proprietes(props: {
  ctx: Contexte;
  schema: Schema;
  valeur: Valeur;
  lieu: Lieu;
  profondeur: number;
  /** Déjà dans un volet avancé : pas de second volet. */
  toutAfficher?: boolean;
}) {
  const { ctx, schema, lieu } = props;
  const objet = (props.valeur && typeof props.valeur === "object" ? props.valeur : {}) as Record<string, Valeur>;
  const entrees = entreesVisibles(ctx, schema, objet, lieu);
  // Un petit objet (un plafond : coût, tokens) s'affiche d'un bloc, sans volet avancé.
  const toutAfficher = props.toutAfficher || (props.profondeur > 1 && entrees.length <= 4);
  const collections = props.profondeur === 0 ? (ctx.pres.collections ?? []) : [];
  const enCollection = entrees.filter((e) => collections.includes(e.cle));
  const reste = entrees.filter((e) => !collections.includes(e.cle));
  const principaux = toutAfficher ? reste : reste.filter((e) => !estAvance(ctx, e, props.profondeur));
  const avances = toutAfficher ? [] : reste.filter((e) => estAvance(ctx, e, props.profondeur));
  const supplementaires = typeof schema.additionalProperties === "object" ? schema.additionalProperties : null;
  const champ = (e: Entree, dansAvance: boolean) => (
    <Champ key={e.cle} ctx={ctx} cle={e.cle} schema={e.schema} valeur={objet[e.cle]} lieu={e.lieu} profondeur={props.profondeur} requis={e.requis} dansAvance={dansAvance} />
  );
  const grille = <div className="grille-12">{principaux.map((e) => champ(e, props.toutAfficher ?? false))}</div>;
  return (
    <>
      <Erreurs ctx={ctx} chemin={lieu.chemin} />
      {principaux.length && props.profondeur === 0 && ctx.pres.premierNiveau?.length ? grille : null}
      {enCollection.map((e) => (
        <Collection key={e.cle} ctx={ctx} cle={e.cle} schema={e.schema} valeur={objet[e.cle]} lieu={e.lieu} />
      ))}
      {principaux.length && !(props.profondeur === 0 && ctx.pres.premierNiveau?.length) ? grille : null}
      {supplementaires ? (
        <Dictionnaire ctx={ctx} schema={supplementaires} objet={objet} connues={new Set(entrees.map((e) => e.cle))} lieu={lieu} profondeur={props.profondeur} />
      ) : null}
      {avances.length ? (
        <VoletAvance ctx={ctx} entrees={avances} objet={objet} titre={props.profondeur === 0 && collections.length ? "Réglages communs" : undefined}>
          <div className="grille-12">{avances.map((e) => champ(e, true))}</div>
        </VoletAvance>
      ) : null}
    </>
  );
}

function VoletAvance(props: { ctx: Contexte; entrees: Entree[]; objet: Record<string, Valeur>; titre?: string; children: ReactNode }) {
  const modifies = props.entrees.filter((e) => props.objet[e.cle] !== undefined).length;
  const ouvert = props.entrees.some((e) => aDesErreurs(props.ctx, e.lieu.chemin));
  return (
    <details className="volet-avance" open={ouvert || undefined}>
      <summary>
        {props.titre ?? "Réglages avancés"}{" "}
        <span className="attenue petit">
          · {modifies ? `${modifies} réglage${modifies > 1 ? "s" : ""} défini${modifies > 1 ? "s" : ""}` : "tous aux valeurs par défaut"}
        </span>
      </summary>
      {props.children}
    </details>
  );
}

function largeurDe(ctx: Contexte, lieu: Lieu, schema: Schema, valeur: Valeur): Largeur {
  const propre = chercher(ctx.pres.largeurs, lieu.motif);
  if (propre) return propre;
  if (estObjet(schema)) return 12;
  const items = itemsDe(schema, ctx.racine);
  if (items) return items.enum ? 12 : estObjet(items) ? 12 : 6;
  if (chercher(ctx.pres.controles, lieu.motif) === "texte-long") return 12;
  if (schema.type === "boolean") return 4;
  if (schema.enum) return 4;
  if (schema.type === "integer" || schema.type === "number") return 3;
  if (typeof valeur === "string" && valeur.length > 60) return 12;
  return 6;
}

function Cellule({ largeur, children }: { largeur: Largeur; children: ReactNode }) {
  return <div className={`col-${largeur}`}>{children}</div>;
}

function Champ(props: {
  ctx: Contexte;
  cle: string | number;
  schema: Schema;
  valeur: Valeur;
  lieu: Lieu;
  profondeur: number;
  requis: boolean;
  dansAvance: boolean;
  /** Titre imposé (élément de collection). */
  titre?: string;
}) {
  const { ctx, lieu, valeur } = props;
  const chemin = lieu.chemin;
  const { schema, nullable } = normaliser(props.schema, ctx.racine);
  const titre = props.titre ?? titreDe(ctx, lieu, props.cle);
  const aide = aideDe(ctx, lieu, schema, valeur);
  const messages = ctx.erreurs.get(cleChemin(chemin));
  const controle = chercher(ctx.pres.controles, lieu.motif);
  const largeur = largeurDe(ctx, lieu, schema, valeur);
  const idGroupe = useId();

  if (estObjet(schema)) {
    const contenu =
      valeur === undefined || valeur === null ? (
        <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier(chemin, {})}>
          Définir {titre.toLowerCase()}
        </Button>
      ) : (
        <>
          <Proprietes ctx={ctx} schema={schema} valeur={valeur} lieu={lieu} profondeur={props.profondeur + 1} toutAfficher={props.dansAvance} />
          {nullable || !props.requis ? (
            <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier(chemin, undefined)}>
              Revenir au défaut pour {titre.toLowerCase()}
            </Button>
          ) : null}
        </>
      );
    // Dans un volet avancé, un groupe se replie ; ailleurs c'est une section ouverte.
    if (props.dansAvance) {
      return (
        <div className="col-12">
          <details className="groupe-config" open={aDesErreurs(ctx, chemin) || undefined} role="group" aria-labelledby={idGroupe}>
            <summary id={idGroupe}>{titre}</summary>
            {aide ? <p className="petit attenue">{aide}</p> : null}
            {contenu}
          </details>
        </div>
      );
    }
    return (
      <div className="col-12">
        <section className="section-config" role="group" aria-labelledby={idGroupe}>
          <h3 id={idGroupe} className="titre-section">
            {titre}
          </h3>
          {aide ? <p className="petit attenue">{aide}</p> : null}
          {contenu}
        </section>
      </div>
    );
  }

  if (controle === "horaire") {
    const parent = lire(ctx.courante, chemin.slice(0, -1)) as Record<string, unknown> | undefined;
    return (
      <div className="col-12">
        <SaisieHoraire
          label={titre}
          valeur={typeof valeur === "string" ? valeur : ""}
          fuseau={typeof parent?.fuseau === "string" ? parent.fuseau : null}
          erreur={messages?.join(" ; ")}
          onChange={(cron) => ctx.modifier(chemin, cron)}
        />
      </div>
    );
  }

  const options = chercher(ctx.pres.options, lieu.motif);

  if (controle === "priorite" && (schema.type === "integer" || schema.type === "number")) {
    const courant = valeur ?? schema.default;
    return (
      <Cellule largeur={largeur}>
        <RadioGroup
          className="champ choix-pastilles"
          value={courant === undefined || courant === null ? null : String(courant)}
          onChange={(v) => ctx.modifier(chemin, Number(v))}
          orientation="horizontal"
        >
          <Label className="legende">{titre}</Label>
          <div className="pastilles">
            {Object.entries(options ?? { 1: "1", 2: "2", 3: "3", 4: "4", 5: "5" }).map(([v, l]) => (
              <Radio key={v} value={v} className="pastille-choix">
                {l}
              </Radio>
            ))}
          </div>
          {aide ? <Text slot="description">{aide}</Text> : null}
        </RadioGroup>
        <Erreurs ctx={ctx} chemin={chemin} />
      </Cellule>
    );
  }

  if (schema.enum) {
    const defaut = schema.default !== undefined ? `Par défaut (${libelleOption(ctx, lieu, schema.default)})` : "Non défini";
    const choix = schema.enum.map((v) => ({ id: String(v), libelle: options?.[String(v)] ?? String(v) }));
    return (
      <Cellule largeur={largeur}>
        <div className="champ-config">
          <Liste
            label={titre}
            options={[{ id: "__defaut__", libelle: defaut }, ...choix]}
            valeur={valeur === undefined || valeur === null ? "__defaut__" : String(valeur)}
            onChange={(v) => ctx.modifier(chemin, v === "__defaut__" ? undefined : schema.enum!.find((e) => String(e) === v))}
            aide={aide}
          />
          <Erreurs ctx={ctx} chemin={chemin} />
        </div>
      </Cellule>
    );
  }

  if (schema.type === "boolean") {
    return (
      <Cellule largeur={largeur}>
        <div className="champ-config case-config">
          <Checkbox
            className="case"
            isSelected={valeur === undefined ? schema.default === true : valeur === true}
            onChange={(v) => ctx.modifier(chemin, v)}
          >
            <span className="case-boite" aria-hidden="true" />
            <span>{titre}</span>
          </Checkbox>
          {aide ? <p className="petit attenue">{aide}</p> : null}
          <Erreurs ctx={ctx} chemin={chemin} />
        </div>
      </Cellule>
    );
  }

  const items = itemsDe(schema, ctx.racine);
  if (items) {
    if (estObjet(items)) {
      return (
        <div className="col-12">
          <ListeObjets ctx={ctx} titre={titre} aide={aide} items={items} valeur={valeur} lieu={lieu} profondeur={props.profondeur} idGroupe={idGroupe} />
        </div>
      );
    }
    const liste = Array.isArray(valeur) ? valeur : [];
    if (items.enum) {
      const choisis = new Set(liste.map(String));
      return (
        <Cellule largeur={largeur}>
          <div className="champ" role="group" aria-labelledby={idGroupe}>
            <span id={idGroupe} className="legende">
              {titre}
            </span>
            <div className="pastilles">
              {items.enum.map((v) => (
                <ToggleButton
                  key={String(v)}
                  className="pastille-choix"
                  isSelected={choisis.has(String(v))}
                  onChange={(actif) =>
                    ctx.modifier(chemin, actif ? [...liste, v] : liste.filter((x) => String(x) !== String(v)))
                  }
                >
                  {options?.[String(v)] ?? String(v)}
                </ToggleButton>
              ))}
            </div>
            {aide ? <p className="petit attenue">{aide}</p> : null}
            <Erreurs ctx={ctx} chemin={chemin} />
          </div>
        </Cellule>
      );
    }
    if (items.type === "string" || items.type === "number" || items.type === "integer") {
      return (
        <Cellule largeur={largeur}>
          <Etiquettes
            label={titre}
            aide={aide}
            valeurs={liste.map(String)}
            erreur={messages?.join(" ; ")}
            onChange={(elements) =>
              ctx.modifier(chemin, items.type === "string" ? elements : elements.map((x) => (Number.isNaN(Number(x)) ? x : Number(x))))
            }
          />
        </Cellule>
      );
    }
  }

  if (schema.type === "integer" || schema.type === "number") {
    return (
      <Cellule largeur={largeur}>
        <ChampNumerique
          titre={titre}
          aide={aide}
          messages={messages}
          valeur={valeur}
          nullable={nullable}
          onChange={(v) => ctx.modifier(chemin, v)}
        />
      </Cellule>
    );
  }

  const liste = chercher(ctx.pres.listes, lieu.motif);
  const proposes = liste ? ctx.listes[liste] : undefined;
  if (schema.type === "string" && proposes?.length) {
    return (
      <Cellule largeur={largeur}>
        <ChampPropose
          titre={titre}
          aide={aide}
          messages={messages}
          valeur={typeof valeur === "string" ? valeur : ""}
          proposes={proposes}
          onChange={(t) => ctx.modifier(chemin, t === "" ? (nullable ? null : undefined) : t)}
        />
      </Cellule>
    );
  }

  if (schema.type === "string") {
    const long = controle === "texte-long" || (typeof valeur === "string" && (valeur.includes("\n") || valeur.length > 80));
    return (
      <Cellule largeur={long ? 12 : largeur}>
        <ChampLibre
          titre={titre}
          aide={aide}
          messages={messages}
          multiligne={long}
          autoComplete={AUTOCOMPLETION[String(props.cle)]}
          valeur={typeof valeur === "string" ? valeur : ""}
          onChange={(t) => ctx.modifier(chemin, t === "" ? (nullable ? null : undefined) : t)}
        />
      </Cellule>
    );
  }

  // Union ou forme libre : saisie en JSON.
  return (
    <div className="col-12">
      <ChampJson ctx={ctx} titre={titre} aide={aide} messages={messages} valeur={valeur} chemin={chemin} />
    </div>
  );
}

/** Liste d'objets hors collection (salons, règles de routage, thèmes) : fiches successives. */
function ListeObjets(props: {
  ctx: Contexte;
  titre: string;
  aide: string;
  items: Schema;
  valeur: Valeur;
  lieu: Lieu;
  profondeur: number;
  idGroupe: string;
}) {
  const { ctx, lieu } = props;
  const liste = Array.isArray(props.valeur) ? props.valeur : [];
  return (
    <section className="section-config" role="group" aria-labelledby={props.idGroupe}>
      <h3 id={props.idGroupe} className="titre-section">
        {props.titre} ({liste.length})
      </h3>
      {props.aide ? <p className="petit attenue">{props.aide}</p> : null}
      <Erreurs ctx={ctx} chemin={lieu.chemin} />
      <ol className="liste-config">
        {liste.map((element, i) => (
          <li key={i}>
            <fieldset className="groupe-config">
              <legend>
                {props.titre} n° {i + 1}
                {nomElement(element) ? ` : ${nomElement(element)}` : ""}
              </legend>
              <Proprietes ctx={ctx} schema={props.items} valeur={element} lieu={sous(lieu, i)} profondeur={props.profondeur + 1} toutAfficher />
              <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier(lieu.chemin, liste.filter((_, j) => j !== i))}>
                Retirer {props.titre.toLowerCase()} n° {i + 1}
              </Button>
            </fieldset>
          </li>
        ))}
      </ol>
      <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier(lieu.chemin, [...liste, {}])}>
        Ajouter dans {props.titre.toLowerCase()}
      </Button>
    </section>
  );
}

function nomElement(element: unknown): string {
  if (element && typeof element === "object") {
    const e = element as Record<string, unknown>;
    for (const cle of ["nom", "sujet", "titre"]) if (typeof e[cle] === "string" && e[cle]) return e[cle] as string;
  }
  return "";
}

/**
 * Collection (dictionnaire ou liste d'objets) en liste + fiche : la liste à gauche résume
 * chaque élément, la fiche de l'élément choisi s'affiche à droite.
 */
function Collection(props: { ctx: Contexte; cle: string; schema: Schema; valeur: Valeur; lieu: Lieu }) {
  const { ctx, lieu } = props;
  const { schema } = normaliser(props.schema, ctx.racine);
  const enListe = schema.type === "array";
  const items = enListe
    ? normaliser(schema.items ?? {}, ctx.racine).schema
    : normaliser(typeof schema.additionalProperties === "object" ? schema.additionalProperties : {}, ctx.racine).schema;
  const noms = ctx.pres.noms?.[props.cle] ?? { liste: libelleDe(props.cle), element: "élément" };
  const resume = ctx.pres.resumes?.[props.cle];
  const elements: { id: string; cle: string | number; nom: string; valeur: Record<string, unknown> }[] = enListe
    ? (Array.isArray(props.valeur) ? props.valeur : []).map((v, i) => ({
        id: String(i),
        cle: i,
        nom: nomElement(v) || `${noms.element} n° ${i + 1}`,
        valeur: (v ?? {}) as Record<string, unknown>,
      }))
    : Object.entries((props.valeur ?? {}) as Record<string, unknown>).map(([k, v]) => ({
        id: k,
        cle: k,
        nom: k,
        valeur: (v ?? {}) as Record<string, unknown>,
      }));
  const [choix, setChoix] = useState<string | null>(null);
  const [nouveau, setNouveau] = useState("");
  const idTitre = useId();
  const courant = elements.find((e) => e.id === choix) ?? elements[0];
  const ajouter = () => {
    if (enListe) {
      const liste = Array.isArray(props.valeur) ? props.valeur : [];
      ctx.modifier(lieu.chemin, [...liste, {}]);
      setChoix(String(liste.length));
    } else {
      const nom = nouveau.trim();
      ctx.modifier([...lieu.chemin, nom], {});
      setChoix(nom);
      setNouveau("");
    }
  };
  const retirer = (e: (typeof elements)[number]) => {
    if (enListe) ctx.modifier(lieu.chemin, (props.valeur as unknown[]).filter((_, j) => j !== e.cle));
    else ctx.modifier([...lieu.chemin, e.cle], undefined);
    setChoix(null);
  };
  const nouveauValide = nouveau.trim() !== "" && !elements.some((x) => x.id === nouveau.trim());
  const enErreur = (e: (typeof elements)[number]) => aDesErreurs(ctx, [...lieu.chemin, e.cle]);

  return (
    <section className="collection" aria-labelledby={idTitre}>
      <div className="collection-liste">
        <h2 id={idTitre} className="titre-section">
          {noms.liste} ({elements.length})
        </h2>
        <Erreurs ctx={ctx} chemin={lieu.chemin} />
        <ul aria-labelledby={idTitre}>
          {elements.map((e) => (
            <li key={e.id}>
              <Button
                className={`bouton element-collection${e === courant ? " courant" : ""}${enErreur(e) ? " en-erreur" : ""}`}
                aria-current={e === courant ? "true" : undefined}
                onPress={() => setChoix(e.id)}
              >
                <strong>{e.nom}</strong>
                {resume ? <span className="petit attenue">{resume(e.valeur, String(e.cle))}</span> : null}
                {enErreur(e) ? <span className="petit texte-erreur">À corriger</span> : null}
              </Button>
            </li>
          ))}
        </ul>
        {enListe ? (
          <Button className="bouton" onPress={ajouter}>
            {noms.ajout ?? `Ajouter : ${noms.element}`}
          </Button>
        ) : (
          <div className="ajout-collection">
            <TextField
              className="champ"
              value={nouveau}
              onChange={setNouveau}
              onKeyDown={(ev) => {
                // Entrée ajoute l'élément sans envoyer le formulaire du fichier.
                if (ev.key === "Enter") {
                  ev.preventDefault();
                  if (nouveauValide) ajouter();
                }
              }}
            >
              <Label>{noms.champ ?? "Nom du nouvel élément"}</Label>
              <Input spellCheck={false} />
              <Text slot="description">Minuscules, chiffres et tirets{noms.exemple ? `, par exemple ${noms.exemple}` : ""}.</Text>
            </TextField>
            <Button className="bouton" isDisabled={!nouveauValide} onPress={ajouter}>
              {noms.ajout ?? "Ajouter"}
            </Button>
          </div>
        )}
      </div>
      <div className="collection-fiche">
        {courant ? (
          <section role="group" aria-labelledby={`${idTitre}-fiche`}>
            <div className="entete-fiche">
              <h2 id={`${idTitre}-fiche`}>{courant.nom}</h2>
              <Button className="bouton secondaire petit-bouton" onPress={() => retirer(courant)}>
                Retirer « {courant.nom} »
              </Button>
            </div>
            {resume ? <p className="attenue">{resume(courant.valeur, String(courant.cle))}</p> : null}
            <Proprietes
              key={courant.id}
              ctx={ctx}
              schema={items}
              valeur={courant.valeur}
              lieu={sous(lieu, courant.cle, true)}
              profondeur={1}
            />
          </section>
        ) : (
          <p className="attenue">Aucun élément pour l'instant : ajoutez-en un avec le champ de gauche.</p>
        )}
      </div>
    </section>
  );
}

function Dictionnaire(props: {
  ctx: Contexte;
  schema: Schema;
  objet: Record<string, Valeur>;
  connues: Set<string>;
  lieu: Lieu;
  profondeur: number;
}) {
  const { ctx, lieu } = props;
  const [nouvelle, setNouvelle] = useState("");
  const cles = Object.keys(props.objet).filter((c) => !props.connues.has(c));
  const nom = cleChemin(lieu.chemin) || "racine";
  const derniere = lieu.chemin.at(-1);
  return (
    <div className="groupe-config dictionnaire">
      {cles.map((cle) => (
        <div key={cle} className="entree-dictionnaire">
          <div className="grille-12">
            <Champ
              ctx={ctx}
              cle={cle}
              titre={cle}
              schema={props.schema}
              valeur={props.objet[cle]}
              lieu={sous(lieu, cle, true)}
              profondeur={props.profondeur}
              requis={false}
              dansAvance={false}
            />
          </div>
          <Button className="bouton secondaire petit-bouton" onPress={() => ctx.modifier([...lieu.chemin, cle], undefined)}>
            Retirer « {cle} »
          </Button>
        </div>
      ))}
      <div className="barre-outils">
        <TextField className="champ" value={nouvelle} onChange={setNouvelle}>
          <Label>Nouvelle entrée{derniere !== undefined ? ` dans ${libelleDe(String(derniere)).toLowerCase()}` : ""}</Label>
          <Input />
        </TextField>
        <Button
          className="bouton secondaire"
          isDisabled={!nouvelle.trim() || nouvelle.trim() in props.objet}
          aria-label={`Ajouter l'entrée dans ${nom}`}
          onPress={() => {
            const { schema } = normaliser(props.schema, ctx.racine);
            const vide = schema.type === "object" ? {} : schema.type === "array" ? [] : (schema.default ?? "");
            ctx.modifier([...lieu.chemin, nouvelle.trim()], vide);
            setNouvelle("");
          }}
        >
          Ajouter
        </Button>
      </div>
    </div>
  );
}

// Données propres à l'utilisateur : finalité du champ pour le navigateur (RGAA 11.13).
const AUTOCOMPLETION: Record<string, string> = { utilisateur: "username", adresse: "email" };

function ChampNumerique(props: {
  titre: string;
  aide: string;
  messages: string[] | undefined;
  valeur: Valeur;
  nullable: boolean;
  onChange: (v: Valeur) => void;
}) {
  const formater = (v: Valeur) => (v === undefined || v === null ? "" : String(v));
  const [saisie, setSaisie] = useState(() => formater(props.valeur));
  const dernierEmis = useRef<Valeur>(props.valeur);

  useEffect(() => {
    if (Object.is(props.valeur, dernierEmis.current)) return;
    dernierEmis.current = props.valeur;
    setSaisie(formater(props.valeur));
  }, [props.valeur]);

  return (
    <ChampLibre
      titre={props.titre}
      aide={props.aide}
      messages={props.messages}
      numerique
      valeur={saisie}
      onChange={(t) => {
        setSaisie(t);
        const propre = t.trim().replace(",", ".");
        if (!propre) {
          const suivant = props.nullable && props.valeur === null ? null : undefined;
          dernierEmis.current = suivant;
          props.onChange(suivant);
          return;
        }
        if (propre === "-" || propre === "+" || propre === "." || propre === "-." || propre === "+.") {
          return;
        }
        const num = Number(propre);
        if (Number.isNaN(num)) {
          dernierEmis.current = t;
          props.onChange(t);
          return;
        }
        dernierEmis.current = num;
        props.onChange(num);
      }}
    />
  );
}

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
    <TextField className="champ" value={props.valeur} onChange={props.onChange} isInvalid={props.messages !== undefined} validationBehavior="aria">
      <Label>{props.titre}</Label>
      {props.multiligne ? <TextArea rows={5} /> : <Input inputMode={props.numerique ? "decimal" : undefined} autoComplete={props.autoComplete} />}
      {props.aide ? <Text slot="description">{props.aide}</Text> : null}
      <FieldError className="champ-erreur">{props.messages?.join(" ; ")}</FieldError>
    </TextField>
  );
}

/** Texte avec propositions tirées de l'installation ; une autre valeur reste permise. */
function ChampPropose(props: {
  titre: string;
  aide: string;
  messages: string[] | undefined;
  valeur: string;
  proposes: string[];
  onChange: (t: string) => void;
}) {
  return (
    <ComboBox
      className="champ"
      inputValue={props.valeur}
      onInputChange={props.onChange}
      allowsCustomValue
      isInvalid={props.messages !== undefined}
      validationBehavior="aria"
    >
      <Label>{props.titre}</Label>
      <div className="groupe-combo">
        <Input spellCheck={false} />
        <Button className="bouton secondaire combo-bouton" aria-label="Liste des valeurs connues">
          <span aria-hidden="true">▾</span>
        </Button>
      </div>
      {props.aide ? <Text slot="description">{props.aide}</Text> : null}
      <FieldError className="champ-erreur">{props.messages?.join(" ; ")}</FieldError>
      <Popover className="surcouche">
        <ListBox className="liste-options" items={props.proposes.map((p) => ({ id: p }))}>
          {(p) => (
            <ListBoxItem className="option" id={p.id} textValue={p.id}>
              {p.id}
            </ListBoxItem>
          )}
        </ListBox>
      </Popover>
    </ComboBox>
  );
}

function ChampJson(props: { ctx: Contexte; titre: string; aide: string; messages: string[] | undefined; valeur: Valeur; chemin: Chemin }) {
  const [texte, setTexte] = useState(props.valeur === undefined ? "" : JSON.stringify(props.valeur, null, 2));
  const [illisible, setIllisible] = useState(false);
  const messages = illisible ? ["JSON illisible : vérifiez guillemets et virgules"] : props.messages;
  return (
    <ChampLibre
      titre={props.titre}
      aide={`${props.aide} Saisie en JSON (texte entre guillemets, listes entre crochets).`.trim()}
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
