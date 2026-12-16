// Ce que savent les agents : souvenirs de la mémoire, sources du RAG et compétences (partagées
// dans l'annuaire, EF-AGT-06, ou propres à un agent). Supprimer un souvenir ou retirer une
// source passe par une confirmation qui le nomme (EF-GUI-05).

import { useCallback, useEffect, useState } from "react";
import { api, dateLisible } from "../api";
import type { Competence, SourceRag, Souvenir } from "../api";
import { Liste } from "../composants/Champs";
import { BoutonSuppression } from "../composants/Confirmation";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

const LIBELLES_ETAGE: Record<string, string> = { projet: "Projet", transprojet: "Transprojet", archive: "Archive" };
const LIBELLES_STATUT: Record<string, string> = {
  actif: "Actif",
  a_valider: "À valider",
  remplace: "Remplacé",
  fusionne: "Fusionné",
};
const LIBELLES_TYPE_SOURCE: Record<string, string> = {
  dossier: "Dossier",
  depot: "Dépôt git",
  web: "Site web",
  email: "Boîte e-mail",
};

function extrait(texte: string, longueur = 80): string {
  const ligne = texte.replace(/\s+/g, " ").trim();
  return ligne.length > longueur ? `${ligne.slice(0, longueur - 1)}…` : ligne;
}

export function PageConnaissances() {
  return (
    <>
      <Memoire />
      <Sources />
      <Competences />
    </>
  );
}

function Erreur({ message }: { message: string | null }) {
  return message ? (
    <MessageErreur message={message} />
  ) : null;
}

function Memoire() {
  const { etat, annoncer } = useDirect();
  const agents = (etat?.agents ?? []).map((a) => a.nom);
  const [agent, setAgent] = useState("");
  const choisi = agent || agents[0] || "";
  const [souvenirs, setSouvenirs] = useState<Souvenir[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  const lire = useCallback(() => {
    if (!choisi) return;
    api
      .memoire(choisi)
      .then((r) => {
        setSouvenirs(r.souvenirs);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [choisi]);
  useEffect(lire, [lire]);

  return (
    <section aria-labelledby="titre-memoire" className="carte-surface">
      <h2 id="titre-memoire">Mémoire</h2>
      {agents.length > 1 ? (
        <Liste
          label="Agent"
          options={agents.map((a) => ({ id: a, libelle: a }))}
          valeur={choisi}
          onChange={setAgent}
        />
      ) : null}
      <Erreur message={erreur} />
      {!choisi ? (
        <p>Aucun agent.</p>
      ) : souvenirs === null ? (
        <p>Chargement…</p>
      ) : souvenirs.length === 0 ? (
        <p>La mémoire de {choisi} est vide.</p>
      ) : (
        <div className="defilement">
          <table className="tableau">
            <caption className="visuellement-cache">Souvenirs de {choisi}, le plus récent d'abord</caption>
            <thead>
              <tr>
                <th scope="col">Souvenir</th>
                <th scope="col">Étage</th>
                <th scope="col">Statut</th>
                <th scope="col">Usages</th>
                <th scope="col">Modifié le</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {souvenirs.map((s) => (
                <tr key={s.id}>
                  <th scope="row">{s.contenu}</th>
                  <td>
                    {LIBELLES_ETAGE[s.etage] ?? s.etage}
                    {s.projet ? ` (${s.projet})` : ""}
                    {s.nature === "lecon" ? ", leçon" : ""}
                  </td>
                  <td>{LIBELLES_STATUT[s.statut] ?? s.statut}</td>
                  <td>{s.usages}</td>
                  <td>{dateLisible(s.modifie_le)}</td>
                  <td>
                    <BoutonSuppression
                      petit
                      libelle="Supprimer"
                      cible={`le souvenir « ${extrait(s.contenu)} »`}
                      consequence="Il disparaît de la mémoire de l'agent et de son index : l'agent ne pourra plus s'en servir. Un point de sauvegarde antérieur le garde."
                      onConfirmer={async () => {
                        await api.supprimerSouvenir(choisi, s.id);
                        annoncer(`Souvenir « ${extrait(s.contenu, 40)} » supprimé.`);
                        lire();
                      }}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Sources() {
  const { annoncer } = useDirect();
  const [sources, setSources] = useState<SourceRag[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  const lire = useCallback(() => {
    api
      .sourcesRag()
      .then((r) => {
        setSources(r.sources);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);
  useEffect(lire, [lire]);

  return (
    <section aria-labelledby="titre-sources-rag" className="carte-surface">
      <h2 id="titre-sources-rag">Sources du RAG</h2>
      <p className="petit attenue">
        Déclarées dans sources.yaml ; chaque agent les réindexe à leur intervalle. Ajouter une source : « estran rag
        indexer ».
      </p>
      <Erreur message={erreur} />
      {sources === null ? (
        <p>Chargement…</p>
      ) : sources.length === 0 ? (
        <p>Aucune source déclarée.</p>
      ) : (
        <div className="defilement">
          <table className="tableau">
            <caption className="visuellement-cache">Sources déclarées, par agent</caption>
            <thead>
              <tr>
                <th scope="col">Source</th>
                <th scope="col">Agent</th>
                <th scope="col">Type</th>
                <th scope="col">Cible</th>
                <th scope="col">Intervalle</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((s) => (
                <tr key={`${s.agent}/${s.nom}`}>
                  <th scope="row">{s.nom}</th>
                  <td>{s.agent}</td>
                  <td>{LIBELLES_TYPE_SOURCE[s.type] ?? s.type}</td>
                  <td>{s.cible}</td>
                  <td>{s.intervalle_minutes.toLocaleString("fr-FR")} min</td>
                  <td>
                    <BoutonSuppression
                      petit
                      libelle="Retirer"
                      cible={`la source « ${s.nom} » de ${s.agent}`}
                      consequence="Sa déclaration et toutes ses portions indexées sont supprimées ; les documents d'origine ne sont pas touchés."
                      onConfirmer={async () => {
                        const r = await api.retirerSource(s.agent, s.nom);
                        annoncer(`Source « ${s.nom} » retirée (${r.portions_retirees} portions).`);
                        lire();
                      }}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Competences() {
  const [competences, setCompetences] = useState<Competence[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    api
      .competences()
      .then((r) => setCompetences(r.competences))
      .catch((e: Error) => setErreur(e.message));
  }, []);

  const partagees = (competences ?? []).filter((c) => c.partagee);
  const propres = (competences ?? []).filter((c) => !c.partagee);

  return (
    <section aria-labelledby="titre-competences" className="carte-surface">
      <h2 id="titre-competences">Compétences</h2>
      <Erreur message={erreur} />
      {competences === null ? (
        <p>Chargement…</p>
      ) : competences.length === 0 ? (
        <p>Aucune compétence en service.</p>
      ) : (
        <>
          <h3>Partagées dans l'annuaire ({partagees.length})</h3>
          <ListeCompetences liste={partagees} vide="Aucune compétence partagée." />
          <h3>Propres à un agent ({propres.length})</h3>
          <ListeCompetences liste={propres} vide="Aucune." />
        </>
      )}
    </section>
  );
}

function ListeCompetences({ liste, vide }: { liste: Competence[]; vide: string }) {
  if (!liste.length) return <p>{vide}</p>;
  return (
    <ul className="liste-propositions">
      {liste.map((c) => (
        <li key={c.id}>
          <article aria-labelledby={`competence-${c.id}`}>
            <h4 id={`competence-${c.id}`}>
              {c.nom}
              <span className="petit attenue">
                {" "}
                · v{c.version} · {c.agent ?? "propriétaire"}
              </span>
            </h4>
            <p>{c.description}</p>
            <details className="petit">
              <summary>Procédure complète de {c.nom}</summary>
              <pre className="texte-preformate">{c.contenu}</pre>
            </details>
          </article>
        </li>
      ))}
    </ul>
  );
}
