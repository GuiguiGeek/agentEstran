// Ce que savent les agents : souvenirs de la mémoire, sources du RAG et compétences (partagées
// dans l'annuaire, EF-AGT-06, ou propres à un agent). Supprimer un souvenir ou retirer une
// source passe par une confirmation qui le nomme (EF-GUI-05). Les propositions du curateur
// en attente se tranchent ici, avec les citations du propriétaire qui les justifient ; celles
// qu'il a écartées faute de preuve restent visibles (ADR 0095).

import { useCallback, useEffect, useState } from "react";
import { Button } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { Competence, DemandeValidation, SourceRag, Souvenir } from "../api";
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
/** Pourquoi le curateur demande votre avis (ADR 0016, 0095). */
const LIBELLES_MOTIF: Record<string, string> = {
  sans_preuve: "Aucune de vos phrases ne le justifie",
  confiance_faible: "Curateur peu sûr de lui",
  conflit: "Contredit un souvenir existant",
  competence: "Nouvelle compétence",
  preuve_introuvable: "Citation introuvable dans vos messages",
};
const LIBELLES_DESTINATION: Record<string, string> = {
  projet: "projet",
  transprojet: "tous les projets",
  bible: "bible",
  competence: "compétence",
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
      {choisi ? <Validation agent={choisi} apresDecision={lire} /> : null}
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
                  <th scope="row">
                    {s.contenu}
                    <Citations textes={(s.sources ?? []).flatMap((x) => (x.type === "citation" && x.texte ? [x.texte] : []))} />
                  </th>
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

function Citations({ textes, introuvables = false }: { textes: string[]; introuvables?: boolean }) {
  if (!textes.length) return null;
  return (
    <ul className="liste-simple petit attenue">
      {textes.map((c) => (
        <li key={c}>
          {introuvables ? "Citation introuvable" : "Vous avez écrit"} : « {c} »
        </li>
      ))}
    </ul>
  );
}

function Validation({ agent, apresDecision }: { agent: string; apresDecision: () => void }) {
  const { annoncer } = useDirect();
  const [donnees, setDonnees] = useState<{ en_attente: DemandeValidation[]; rejets_preuve: DemandeValidation[] } | null>(
    null,
  );
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState<string | null>(null);

  const lire = useCallback(() => {
    api
      .validationsMemoire(agent)
      .then((r) => {
        setDonnees(r);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [agent]);
  useEffect(lire, [lire]);

  async function decider(d: DemandeValidation, accepter: boolean) {
    setEnCours(d.id);
    try {
      await api.deciderValidation(agent, d.id, accepter ? "accepter" : "rejeter");
      annoncer(`Proposition « ${extrait(d.contenu, 40)} » ${accepter ? "acceptée" : "refusée"}.`);
      lire();
      apresDecision();
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(null);
    }
  }

  if (donnees === null) return <Erreur message={erreur} />;
  const { en_attente: attente, rejets_preuve: rejets } = donnees;
  return (
    <section aria-labelledby="titre-validation-memoire">
      <h3 id="titre-validation-memoire">À valider ({attente.length})</h3>
      <Erreur message={erreur} />
      {attente.length === 0 ? (
        <p className="petit attenue">Rien en attente : le curateur n'a besoin de vous pour aucun souvenir.</p>
      ) : (
        <ul className="liste-propositions">
          {attente.map((d) => (
            <li key={d.id}>
              <article className="fiche-carte" aria-labelledby={`validation-${d.id}`}>
                <p id={`validation-${d.id}`}>
                  <strong>{d.contenu}</strong>
                </p>
                <p className="petit attenue">
                  {LIBELLES_MOTIF[d.motif] ?? d.motif} · {LIBELLES_DESTINATION[d.destination] ?? d.destination}
                  {d.projet ? ` (${d.projet})` : ""} · confiance {Math.round(d.confiance * 100)} % ·{" "}
                  {dateLisible(d.cree_le)}
                </p>
                <Citations textes={d.preuves} />
                {d.justification ? <p className="petit">{d.justification}</p> : null}
                <div className="actions">
                  <Button className="bouton" isDisabled={enCours === d.id} onPress={() => void decider(d, true)}>
                    Accepter<span className="visuellement-cache"> : {extrait(d.contenu)}</span>
                  </Button>
                  <Button
                    className="bouton secondaire"
                    isDisabled={enCours === d.id}
                    onPress={() => void decider(d, false)}
                  >
                    Refuser<span className="visuellement-cache"> : {extrait(d.contenu)}</span>
                  </Button>
                </div>
              </article>
            </li>
          ))}
        </ul>
      )}
      {rejets.length ? (
        <details className="petit">
          <summary>Écartés faute de preuve ({rejets.length})</summary>
          <p className="attenue">
            Le curateur vous a prêté des mots que vous n'avez pas écrits (erreur du modèle ou page piégée) : rien
            n'a été retenu.
          </p>
          <ul className="liste-simple">
            {rejets.map((d) => (
              <li key={d.id}>
                {d.contenu} ({dateLisible(d.cree_le)})
                <Citations textes={d.preuves_introuvables} introuvables />
              </li>
            ))}
          </ul>
        </details>
      ) : null}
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
