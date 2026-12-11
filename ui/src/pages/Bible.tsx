// Bible des projets (EF-QUA-03, EF-BIB) : toute décision et toute action de l'agent est
// retrouvable depuis le tableau de bord, par projet, nature ou recherche plein texte.

import { useEffect, useState } from "react";
import { Button, Checkbox, Form } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { Bible, EntreeBible } from "../api";
import { ChampTexte, Liste } from "../composants/Champs";
import { BoutonDetail } from "../composants/DetailCarte";
import { MessageErreur } from "../composants/Erreur";

const NATURES = [
  { id: "toutes", libelle: "Toutes" },
  { id: "decision", libelle: "Décisions" },
  { id: "action", libelle: "Actions" },
  { id: "note", libelle: "Notes" },
];

const LIBELLES_NATURE: Record<string, string> = { decision: "Décision", action: "Action", note: "Note" };
const LIBELLES_STATUT: Record<string, string> = { active: "Active", remplacee: "Remplacée", annulee: "Annulée" };

export function PageBible() {
  const [agent, setAgent] = useState("");
  const [projet, setProjet] = useState("");
  const [nature, setNature] = useState("toutes");
  const [recherche, setRecherche] = useState("");
  const [cherchee, setCherchee] = useState("");
  const [toutes, setToutes] = useState(false);
  const [bible, setBible] = useState<Bible | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    let actif = true;
    api
      .bible({ agent, projet, nature: nature === "toutes" ? "" : nature, q: cherchee, toutes })
      .then((b) => {
        if (!actif) return;
        setBible(b);
        setErreur(null);
      })
      .catch((e: Error) => actif && setErreur(e.message));
    return () => {
      actif = false;
    };
  }, [agent, projet, nature, cherchee, toutes]);

  if (erreur)
    return (
      <MessageErreur message={erreur} />
    );
  if (!bible) return <p>Chargement de la bible…</p>;
  if (!bible.agent) return <p>Aucun agent.</p>;

  return (
    <>
      <p>
        Décisions, actions et notes consignées par chaque agent, projet par projet. Une entrée remplacée ou annulée reste
        consultable.
      </p>
      <Form
        className="grille-12 filtres"
        aria-label="Filtres de la bible"
        onSubmit={(e) => {
          e.preventDefault();
          setCherchee(recherche.trim());
        }}
      >
        <div className="col-12 groupe-recherche">
          <ChampTexte label="Rechercher" valeur={recherche} onChange={setRecherche} />
          <Button type="submit" className="bouton">
            Chercher
          </Button>
        </div>
        {bible.agents.length > 1 ? (
          <div className="col-4">
            <Liste
              label="Agent"
              options={bible.agents.map((a) => ({ id: a, libelle: a }))}
              valeur={bible.agent}
              onChange={(a) => {
                setAgent(a);
                setProjet("");
              }}
            />
          </div>
        ) : null}
        {bible.projets.length ? (
          <div className="col-4">
            <Liste
              label="Projet"
              options={bible.projets.map((p) => ({ id: p, libelle: p }))}
              valeur={bible.projet ?? ""}
              onChange={setProjet}
            />
          </div>
        ) : null}
        <div className="col-4">
          <Liste label="Nature" options={NATURES} valeur={nature} onChange={setNature} />
        </div>
        <div className="col-12">
          <Checkbox className="case" isSelected={toutes} onChange={setToutes}>
            <span className="case-boite" aria-hidden="true" />
            <span>Inclure les entrées remplacées et annulées</span>
          </Checkbox>
        </div>
      </Form>
      {!bible.projet ? (
        <p>La bible de {bible.agent} est encore vide.</p>
      ) : (
        <section aria-labelledby="titre-entrees">
          <h2 id="titre-entrees">
            {bible.projet} : {bible.entrees.length} entrée{bible.entrees.length > 1 ? "s" : ""}
            {cherchee ? ` pour « ${cherchee} »` : ""}
          </h2>
          {bible.entrees.length === 0 ? (
            <p>Aucune entrée ne correspond.</p>
          ) : (
            <ol className="liste-propositions" aria-label={`Entrées de la bible de ${bible.projet}`}>
              {bible.entrees.map((e) => (
                <li key={e.id}>
                  <FicheEntree entree={e} agent={bible.agent!} />
                </li>
              ))}
            </ol>
          )}
        </section>
      )}
    </>
  );
}

function FicheEntree({ entree: e, agent }: { entree: EntreeBible; agent: string }) {
  const details = Object.entries(e.details).filter(([, v]) => v !== null && v !== "");
  return (
    <article className="carte-surface" aria-labelledby={`entree-${e.id}`}>
      <h3 id={`entree-${e.id}`}>{e.enonce}</h3>
      <p className="petit attenue">
        {LIBELLES_NATURE[e.nature] ?? e.nature} · {dateLisible(e.date)} · {e.auteur}
        {e.statut !== "active" ? ` · ${LIBELLES_STATUT[e.statut] ?? e.statut}` : ""}
      </p>
      {e.justification ? <p>Justification : {e.justification}</p> : null}
      {e.alternatives.length ? <p>Alternatives écartées : {e.alternatives.join(" ; ")}</p> : null}
      {details.length ? (
        <dl className="details">
          {details.map(([cle, valeur]) => (
            <div key={cle}>
              <dt>{cle}</dt>
              <dd>{typeof valeur === "string" ? valeur : JSON.stringify(valeur)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {e.carte ? <BoutonDetail agent={agent} carte={e.carte} titre={e.enonce} /> : null}
    </article>
  );
}
