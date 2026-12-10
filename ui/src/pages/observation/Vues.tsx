// Vues Contexte, Routage, Mémoire, RAG, Flux du kanban et Inter-agents (EF-VIS-04, 06 à 10).
// Chaque graphique a sa description et son tableau de données (composant Graphique).

import { useState } from "react";
import { Button, Form } from "react-aria-components";
import { api, dateLisible, heureCourte, jourCourt, LIBELLES_ETATS_CARTE } from "../../api";
import type { EssaiRag } from "../../api";
import { ChampTexte, Liste } from "../../composants/Champs";
import { useDirect } from "../../direct";
import { Graphe } from "../../composants/Graphe";
import { Graphique } from "../../composants/Graphique";
import { duree } from "./Chronologie";
import { useVue } from "./Filtres";

const nombre = (v: number) => v.toLocaleString("fr-FR");
const tokens = (v: number) => `${v.toLocaleString("fr-FR")} tokens`;

function Etat({ erreur, charge, children }: { erreur: string | null; charge: boolean; children: () => React.ReactNode }) {
  if (erreur)
    return (
      <p className="message erreur" role="alert">
        {erreur}
      </p>
    );
  return charge ? <>{children()}</> : <p>Chargement…</p>;
}

// --- Contexte (EF-VIS-04) ---------------------------------------------------------------

export function VueContexte() {
  const { donnees, erreur } = useVue(api.vueContexte);
  return (
    <Etat erreur={erreur} charge={donnees !== null}>
      {() => {
        const d = donnees!;
        const max = Math.max(0, ...d.tours.map((t) => t.tokens));
        return (
          <>
            <Graphique
              titre="Taille du contexte à chaque tour (tokens)"
              description={
                d.tours.length
                  ? `${d.tours.length} tours, maximum ${nombre(max)} tokens${d.seuil ? `, seuil de compaction ${nombre(d.seuil)}` : ""}, ${d.compactions.length} compactions.`
                  : "Aucun tour."
              }
              type="courbes"
              categories={d.tours.map((t) => heureCourte(t.instant))}
              series={[{ nom: "Contexte", valeurs: d.tours.map((t) => t.tokens) }]}
              seuils={d.seuil ? [{ valeur: d.seuil, libelle: "Seuil" }] : []}
              formatValeur={nombre}
              min={0}
              enteteCategories="Heure"
            />
            <section aria-labelledby="titre-compactions">
              <h2 id="titre-compactions">Compactions ({d.compactions.length})</h2>
              {d.compactions.length ? (
                <div className="defilement">
                  <table className="tableau">
                    <caption className="visuellement-cache">Effet de chaque compaction</caption>
                    <thead>
                      <tr>
                        <th scope="col">Instant</th>
                        <th scope="col">Agent</th>
                        <th scope="col">Avant</th>
                        <th scope="col">Après</th>
                        <th scope="col">Seuil</th>
                        <th scope="col">Étapes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.compactions.map((c, i) => (
                        <tr key={`${c.instant}-${i}`}>
                          <td>{dateLisible(c.instant)}</td>
                          <td>{c.agent}</td>
                          <td>{c.avant === null ? "—" : tokens(c.avant)}</td>
                          <td>{c.apres === null ? "—" : tokens(c.apres)}</td>
                          <td>{c.seuil === null ? "—" : nombre(c.seuil)}</td>
                          <td>{c.etapes.join(", ") || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="attenue">Aucune compaction sur la période.</p>
              )}
            </section>
          </>
        );
      }}
    </Etat>
  );
}

// --- Routage (EF-VIS-06) ----------------------------------------------------------------

export function VueRoutage() {
  const { donnees, erreur } = useVue(api.vueRoutage);
  return (
    <Etat erreur={erreur} charge={donnees !== null}>
      {() => {
        const d = donnees!;
        return (
          <>
            <p role="status">
              {d.niveaux.reduce((t, n) => t + n.boucles, 0)} boucles routées, {d.escalades} escalades.
            </p>
            <Graphique
              titre="Boucles par niveau de modèle"
              description={d.niveaux
                .map((n) => `${n.niveau} : ${n.boucles} boucles, ${n.taux_reussite === null ? "aucune conclue" : `${Math.round(n.taux_reussite * 100)} % réussies`}`)
                .join(" ; ")}
              type="barres-empilees"
              categories={d.niveaux.map((n) => n.niveau)}
              series={[
                { nom: "Réussies", valeurs: d.niveaux.map((n) => n.reussies) },
                { nom: "Autres issues", valeurs: d.niveaux.map((n) => n.conclues - n.reussies) },
                { nom: "En cours", valeurs: d.niveaux.map((n) => n.boucles - n.conclues) },
              ]}
              formatValeur={nombre}
              enteteCategories="Niveau"
            />
            <section aria-labelledby="titre-flux-niveaux">
              <h2 id="titre-flux-niveaux">Du niveau initial au niveau final, par carte</h2>
              {d.flux.length ? (
                <ul className="liste-simple">
                  {d.flux.map((f) => (
                    <li key={`${f.initial}>${f.final}`}>
                      {f.initial === f.final ? `Restées en ${f.initial}` : `De ${f.initial} vers ${f.final}`} : {f.cartes} carte
                      {f.cartes > 1 ? "s" : ""}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="attenue">Aucune carte routée sur la période.</p>
              )}
            </section>
          </>
        );
      }}
    </Etat>
  );
}

// --- Mémoire (EF-VIS-07) ----------------------------------------------------------------

const CIBLES: Record<string, string> = { souvenir: "Souvenirs", bible: "Bible", validation: "File de validation" };

export function VueMemoire() {
  const { donnees, erreur } = useVue(api.vueMemoire);
  return (
    <Etat erreur={erreur} charge={donnees !== null}>
      {() => {
        const d = donnees!;
        const total = d.ecritures.reduce((t, e) => t + e.valeurs.reduce((a, b) => a + b, 0), 0);
        return (
          <>
            <Graphique
              titre="Écritures du curateur par destination et par jour"
              description={`${total} écritures sur ${d.jours.length} jours.`}
              type="barres-empilees"
              categories={d.jours.map(jourCourt)}
              series={d.ecritures.map((e) => ({ nom: CIBLES[e.cible] ?? e.cible, valeurs: e.valeurs }))}
              formatValeur={nombre}
              enteteCategories="Jour"
            />
            <div className="grille-tables">
              <section aria-labelledby="titre-etages">
                <h2 id="titre-etages">Taille des étages</h2>
                {d.etages.length ? (
                  <dl className="details">
                    {d.etages.map((e) => (
                      <div key={e.etage}>
                        <dt>{e.etage}</dt>
                        <dd>{nombre(e.souvenirs)} souvenirs actifs</dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p className="attenue">Aucun souvenir.</p>
                )}
              </section>
              <section aria-labelledby="titre-file-validation">
                <h2 id="titre-file-validation">File de validation ({d.file_validation.length})</h2>
                {d.file_validation.length ? (
                  <ul className="liste-simple">
                    {d.file_validation.map((v) => (
                      <li key={v.id}>
                        <strong>{v.motif}</strong> ({v.agent}
                        {v.projet ? `, ${v.projet}` : ""}, {dateLisible(v.cree_le)}) : {v.resume || "—"}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="attenue">Rien en attente.</p>
                )}
              </section>
            </div>
          </>
        );
      }}
    </Etat>
  );
}

// --- RAG (EF-VIS-08) --------------------------------------------------------------------

export function VueRag() {
  const { donnees, erreur } = useVue(api.vueRag);
  return (
    <Etat erreur={erreur} charge={donnees !== null}>
      {() => {
        const d = donnees!;
        return (
          <>
            <p role="status">
              {d.requetes} recherches sur la période, dont {d.erreurs} en erreur.
            </p>
            <div className="grille-tables">
              <Graphique
                titre="Candidats apportés par chaque niveau"
                description={d.contributions.map((c) => `${c.niveau} : ${c.candidats}`).join(", ") || "Aucune recherche."}
                type="barres-empilees"
                categories={d.contributions.map((c) => c.niveau)}
                series={[{ nom: "Candidats", valeurs: d.contributions.map((c) => c.candidats) }]}
                formatValeur={nombre}
                enteteCategories="Niveau"
              />
              <Graphique
                titre="Latence des recherches"
                description={d.latences.map((l) => `${l.tranche} : ${l.requetes}`).join(", ")}
                type="barres-empilees"
                categories={d.latences.map((l) => l.tranche)}
                series={d.requetes ? [{ nom: "Recherches", valeurs: d.latences.map((l) => l.requetes) }] : []}
                formatValeur={nombre}
                enteteCategories="Tranche"
              />
            </div>
            <section aria-labelledby="titre-sources">
              <h2 id="titre-sources">Indexation des sources</h2>
              {d.sources.length ? (
                <div className="defilement">
                  <table className="tableau">
                    <caption className="visuellement-cache">Dernière indexation de chaque source</caption>
                    <thead>
                      <tr>
                        <th scope="col">Source</th>
                        <th scope="col">Agent</th>
                        <th scope="col">Dernière</th>
                        <th scope="col">Documents</th>
                        <th scope="col">Portions ajoutées</th>
                        <th scope="col">Supprimées</th>
                        <th scope="col">Durée</th>
                        <th scope="col">Statut</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.sources.map((s) => (
                        <tr key={`${s.agent}-${s.source}`}>
                          <th scope="row">{s.source}</th>
                          <td>{s.agent}</td>
                          <td>{dateLisible(s.derniere)}</td>
                          <td>{s.documents ?? "—"}</td>
                          <td>{s.nouvelles ?? "—"}</td>
                          <td>{s.supprimees ?? "—"}</td>
                          <td>{s.duree_ms === null ? "—" : duree(s.duree_ms)}</td>
                          <td>{s.statut === "erreur" ? "Erreur" : "OK"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="attenue">Aucune indexation sur la période.</p>
              )}
            </section>
            <EssaiRequeteRag />
          </>
        );
      }}
    </Etat>
  );
}

// --- Requête d'essai (EF-RAG-12) --------------------------------------------------------

const LIBELLES_NIVEAUX_RAG: Record<string, string> = {
  vectoriel: "Vectoriel",
  hashtags: "Hashtags",
  texte: "Plein texte",
};

export function EssaiRequeteRag() {
  const { etat } = useDirect();
  const agents = (etat?.agents ?? []).map((a) => ({ id: a.nom, libelle: a.nom }));
  const [agent, setAgent] = useState("");
  const [requete, setRequete] = useState("");
  const [resultat, setResultat] = useState<EssaiRag | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState(false);
  const choisi = agent || agents[0]?.id || "principal";

  const lancer = async () => {
    setEnCours(true);
    setErreur(null);
    try {
      setResultat(await api.essaiRag(choisi, requete.trim()));
    } catch (e) {
      setResultat(null);
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  };

  return (
    <section aria-labelledby="titre-essai-rag">
      <h2 id="titre-essai-rag">Tester une requête</h2>
      <Form
        className="barre-outils"
        onSubmit={(e) => {
          e.preventDefault();
          void lancer();
        }}
      >
        {agents.length > 1 ? <Liste label="Agent interrogé" options={agents} valeur={choisi} onChange={setAgent} /> : null}
        <ChampTexte label="Requête" valeur={requete} onChange={setRequete} requis />
        <Button type="submit" className="bouton" isDisabled={enCours || !requete.trim()}>
          {enCours ? "Recherche…" : "Chercher"}
        </Button>
      </Form>
      {erreur ? (
        <p className="message erreur" role="alert">
          {erreur}
        </p>
      ) : null}
      {resultat ? (
        <>
          <p role="status">
            {resultat.resultats.length} résultats en {resultat.duree_ms.toLocaleString("fr-FR")} ms. Contribution :{" "}
            {resultat.contributions.map((c) => `${LIBELLES_NIVEAUX_RAG[c.niveau] ?? c.niveau} ${c.resultats}`).join(", ")}.
          </p>
          {resultat.resultats.length ? (
            <div className="defilement">
              <table className="tableau">
                <caption className="visuellement-cache">Résultats de la requête d'essai et niveaux qui les ont trouvés</caption>
                <thead>
                  <tr>
                    <th scope="col">Rang</th>
                    <th scope="col">Document</th>
                    <th scope="col">Niveaux</th>
                    <th scope="col">Score</th>
                    <th scope="col">Extrait</th>
                  </tr>
                </thead>
                <tbody>
                  {resultat.resultats.map((r) => (
                    <tr key={`${r.rang}-${r.chemin}`}>
                      <td>{r.rang}</td>
                      <th scope="row">
                        {r.source}/{r.chemin}
                        {r.titres.length ? <span className="attenue"> ({r.titres.join(" › ")})</span> : null}
                      </th>
                      <td>{r.niveaux.map((n) => LIBELLES_NIVEAUX_RAG[n] ?? n).join(", ")}</td>
                      <td>{r.score.toLocaleString("fr-FR", { maximumFractionDigits: 4 })}</td>
                      <td>{r.extrait.slice(0, 160)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

// --- Flux du kanban (EF-VIS-09) ---------------------------------------------------------

export function VueFluxKanban() {
  const { donnees, erreur } = useVue(api.vueKanban);
  return (
    <Etat erreur={erreur} charge={donnees !== null}>
      {() => {
        const d = donnees!;
        const jours = d.jours.map(jourCourt);
        const cycle = d.temps_cycle_h;
        return (
          <>
            <section aria-labelledby="titre-par-etat">
              <h2 id="titre-par-etat">Cartes par état</h2>
              <dl className="details">
                {d.par_etat.map((e) => (
                  <div key={e.etat}>
                    <dt>{LIBELLES_ETATS_CARTE[e.etat] ?? e.etat}</dt>
                    <dd>{e.cartes}</dd>
                  </div>
                ))}
                <div>
                  <dt>Temps de cycle médian</dt>
                  <dd>{cycle.median === null ? "—" : `${cycle.median.toLocaleString("fr-FR")} h (${cycle.cartes} cartes)`}</dd>
                </div>
              </dl>
            </section>
            <Graphique
              titre="Flux cumulé : cartes créées et terminées"
              description={`Sur ${jours.length} jours : ${d.flux_cumule.creees.at(-1) ?? 0} cartes créées en tout, ${d.flux_cumule.terminees.at(-1) ?? 0} terminées.`}
              type="courbes"
              categories={jours}
              series={[
                { nom: "Créées", valeurs: d.flux_cumule.creees },
                { nom: "Terminées", valeurs: d.flux_cumule.terminees },
              ]}
              formatValeur={nombre}
              min={0}
              enteteCategories="Jour"
            />
            <Graphique
              titre="Flux cumulé par état"
              description={
                d.flux_par_etat.length
                  ? `Cartes dans chaque état à la fin du dernier jour : ${d.flux_par_etat
                      .map((e) => `${LIBELLES_ETATS_CARTE[e.etat] ?? e.etat} ${e.valeurs.at(-1) ?? 0}`)
                      .join(", ")}.`
                  : "Aucune carte sur la période."
              }
              type="aires-empilees"
              categories={jours}
              series={d.flux_par_etat.map((e) => ({ nom: LIBELLES_ETATS_CARTE[e.etat] ?? e.etat, valeurs: e.valeurs }))}
              formatValeur={nombre}
              min={0}
              enteteCategories="Jour"
            />
            <Graphique
              titre="Débit : cartes terminées par jour"
              description={`${d.debit.reduce((a, b) => a + b, 0)} cartes terminées sur la période.`}
              type="barres-empilees"
              categories={jours}
              series={[{ nom: "Terminées", valeurs: d.debit }]}
              formatValeur={nombre}
              enteteCategories="Jour"
            />
          </>
        );
      }}
    </Etat>
  );
}

// --- Inter-agents (EF-VIS-10) -----------------------------------------------------------

export function VueInterAgents() {
  const { donnees, erreur } = useVue(api.vueInterAgents);
  return (
    <Etat erreur={erreur} charge={donnees !== null}>
      {() => {
        const d = donnees!;
        const noms = [...new Set(d.liens.flatMap((l) => [l.de, l.vers]))].sort();
        const volume = (n: string) => d.liens.filter((l) => l.de === n).reduce((t, l) => t + l.messages, 0);
        return (
          <>
            {noms.length ? (
              <Graphe
                titre="Qui écrit à qui"
                anime={false}
                noeuds={noms.map((n) => ({
                  id: n,
                  libelle: n,
                  detail: n.startsWith("#") ? "salon" : `${volume(n)} envoyés`,
                  etat: "neutre",
                  description: n.startsWith("#")
                    ? `Salon ${n.slice(1)} du forum.`
                    : `Agent ${n} : ${volume(n)} messages envoyés sur la période.`,
                }))}
                liens={d.liens.map((l) => ({
                  de: l.de,
                  vers: l.vers,
                  poids: l.messages,
                  description: `${l.de} vers ${l.vers} : ${l.messages} messages.`,
                }))}
              />
            ) : (
              <p className="attenue">Aucun échange entre agents sur la période.</p>
            )}
            <div className="grille-tables">
              <section aria-labelledby="titre-fils">
                <h2 id="titre-fils">Fils actifs</h2>
                {d.fils.length ? (
                  <ul className="liste-simple">
                    {d.fils.map((f) => (
                      <li key={f.fil}>
                        {f.espace === "forum" ? `#${f.canal}` : `Direct ${f.canal}`} : {f.messages} messages, entre{" "}
                        {f.participants.join(", ")} (dernier le {dateLisible(f.dernier)})
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="attenue">Aucun fil.</p>
                )}
              </section>
              <section aria-labelledby="titre-forum">
                <h2 id="titre-forum">Fil du forum</h2>
                {d.forum.length ? (
                  <ul className="liste-simple">
                    {d.forum.map((m, i) => (
                      <li key={`${m.instant}-${i}`}>
                        <strong>{m.auteur}</strong> dans #{m.canal} ({dateLisible(m.instant)}) : {m.extrait}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="attenue">Aucun message sur le forum.</p>
                )}
              </section>
            </div>
          </>
        );
      }}
    </Etat>
  );
}
