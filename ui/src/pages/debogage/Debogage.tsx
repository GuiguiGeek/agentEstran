// Débogage (ADR 0054) : journaux de tous les processus d'Estran, filtrables par niveau,
// composant, processus, agent, carte, trace, texte et période ; niveaux réglables à chaud ;
// fichiers de journaux (dont ceux de l'application de bureau) lus par la fin.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Button, Checkbox, CheckboxGroup, Input, Label, Switch, Text, TextField } from "react-aria-components";
import { ChampTexte, Liste } from "../../composants/Champs";
import { useDirect } from "../../direct";
import {
  CLASSES_NIVEAUX,
  LIBELLES_NIVEAUX,
  NIVEAUX,
  debogage,
} from "./api";
import type { ContenuFichier, EtatNiveaux, Entree, FichierJournal, FiltresDebogage, Resume } from "./api";
import "./debogage.css";

export const SOUS_PAGES = [
  { id: "entrees", titre: "Journaux" },
  { id: "niveaux", titre: "Niveaux" },
  { id: "fichiers", titre: "Fichiers" },
];

export function titreDebogage(chemin: string): string {
  const [, , id = "entrees"] = chemin.split("/");
  return `Débogage : ${SOUS_PAGES.find((p) => p.id === id)?.titre ?? "vue inconnue"}`;
}

const PERIODES = [
  { id: "5", libelle: "5 dernières minutes" },
  { id: "15", libelle: "15 dernières minutes" },
  { id: "60", libelle: "Dernière heure" },
  { id: "360", libelle: "6 dernières heures" },
  { id: "1440", libelle: "24 dernières heures" },
  { id: "10080", libelle: "7 derniers jours" },
  { id: "0", libelle: "Dates précises…" },
];

const CLE = "estran:filtres-debogage";
const DEFAUT: FiltresDebogage = { minutes: 60, niveaux: ["INFO", "WARNING", "ERROR", "CRITICAL"] };
const MAXIMUM = 2000;
const TOUS = "";

function lus(): FiltresDebogage {
  try {
    const brut = window.sessionStorage.getItem(CLE);
    return brut ? { ...DEFAUT, ...(JSON.parse(brut) as FiltresDebogage) } : DEFAUT;
  } catch {
    return DEFAUT;
  }
}

const formatHeure = new Intl.DateTimeFormat("fr-FR", {
  day: "2-digit",
  month: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  fractionalSecondDigits: 3,
});

function heure(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : formatHeure.format(d);
}

function taille(octets: number): string {
  if (octets < 1000) return `${octets} o`;
  if (octets < 1_000_000) return `${(octets / 1000).toFixed(1)} ko`;
  return `${(octets / 1_000_000).toFixed(1)} Mo`;
}

function Niveau({ nom }: { nom: string }) {
  return <span className={`pastille ${CLASSES_NIVEAUX[nom] ?? ""}`}>{LIBELLES_NIVEAUX[nom] ?? nom}</span>;
}

/** Champ texte avec suggestions (liste <datalist>) : composants connus, par exemple. */
function ChampSuggestions(props: {
  label: string;
  valeur: string;
  onChange: (v: string) => void;
  suggestions: string[];
  id: string;
  aide?: string;
}) {
  return (
    <TextField className="champ" value={props.valeur} onChange={props.onChange}>
      <Label>{props.label}</Label>
      <Input list={props.id} autoComplete="off" spellCheck={false} />
      {props.aide ? <Text slot="description">{props.aide}</Text> : null}
      <datalist id={props.id}>
        {props.suggestions.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>
    </TextField>
  );
}

export function PageDebogage({ chemin }: { chemin: string }) {
  const [, , id = "entrees"] = chemin.split("/");
  return (
    <>
      <nav aria-label="Vues de débogage">
        <ul className="navigation sous-navigation">
          {SOUS_PAGES.map((p) => (
            <li key={p.id}>
              <a href={`#/debogage/${p.id}`} aria-current={p.id === id ? "page" : undefined}>
                {p.titre}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      {id === "entrees" ? (
        <VueEntrees />
      ) : id === "niveaux" ? (
        <VueNiveaux />
      ) : id === "fichiers" ? (
        <VueFichiers />
      ) : (
        <p>Cette vue n'existe pas.</p>
      )}
    </>
  );
}

// --- Entrées ---------------------------------------------------------------------------------

function VueEntrees() {
  const { etat, annoncer } = useDirect();
  const [filtres, setFiltres] = useState<FiltresDebogage>(lus);
  const [brouillon, setBrouillon] = useState<FiltresDebogage>(filtres);
  const [entrees, setEntrees] = useState<Entree[] | null>(null);
  const [complet, setComplet] = useState(true);
  const [resume, setResume] = useState<Resume | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [direct, setDirect] = useState(true);
  const [suite, setSuite] = useState(false);
  const plusRecente = useRef<string | null>(null);

  useEffect(() => setBrouillon(filtres), [filtres]);
  useEffect(() => {
    try {
      window.sessionStorage.setItem(CLE, JSON.stringify(filtres));
    } catch {
      // stockage indisponible : filtres non gardés
    }
  }, [filtres]);

  useEffect(() => {
    let actif = true;
    setEntrees(null);
    debogage
      .entrees(filtres)
      .then((r) => {
        if (!actif) return;
        setEntrees(r.entrees);
        setComplet(r.complet);
        plusRecente.current = r.entrees[0]?.instant ?? new Date().toISOString();
        setErreur(null);
      })
      .catch((e: Error) => actif && setErreur(e.message));
    return () => {
      actif = false;
    };
  }, [filtres]);

  const minutesResume = filtres.minutes || 1440;
  useEffect(() => {
    let actif = true;
    const lire = () =>
      debogage
        .resume(minutesResume)
        .then((r) => actif && setResume(r))
        .catch(() => undefined);
    void lire();
    const minuterie = window.setInterval(() => void lire(), 30_000);
    return () => {
      actif = false;
      window.clearInterval(minuterie);
    };
  }, [minutesResume]);

function dateLocaleInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

  // Actualisation : seulement les entrées plus récentes que la plus récente affichée.
  useEffect(() => {
    if (!direct || filtres.jusqua) return undefined;
    let actif = true;
    const minuterie = window.setInterval(() => {
      const apres = plusRecente.current;
      if (!apres) return;
      debogage
        .entrees({ ...filtres, minutes: undefined, depuis: undefined }, { apres, limite: 500 })
        .then((r) => {
          if (!actif || r.entrees.length === 0) return;
          const neuves = [...r.entrees].reverse();
          plusRecente.current = neuves[0]?.instant ?? apres;
          setEntrees((avant) => {
            const deja = new Set((avant ?? []).map((e) => e.id));
            const uniques = neuves.filter((e) => !deja.has(e.id));
            return uniques.length ? [...uniques, ...(avant ?? [])].slice(0, MAXIMUM) : (avant ?? []);
          });
          const graves = neuves.filter((e) => e.niveau >= 40).length;
          if (graves > 0) annoncer(graves === 1 ? "Une nouvelle erreur au journal." : `${graves} nouvelles erreurs au journal.`);
        })
        .catch(() => undefined);
    }, 3000);
    return () => {
      actif = false;
      window.clearInterval(minuterie);
    };
  }, [direct, filtres, annoncer]);

  const plusAnciennes = () => {
    const derniere = entrees?.[entrees.length - 1];
    if (!derniere) return;
    setSuite(true);
    debogage
      .entrees(filtres, { avant: derniere.instant })
      .then((r) => {
        setEntrees((avant) => [...(avant ?? []), ...r.entrees]);
        setComplet(r.complet);
      })
      .catch((e: Error) => setErreur(e.message))
      .finally(() => setSuite(false));
  };

  const appliquer = (e: FormEvent) => {
    e.preventDefault();
    setFiltres({ ...brouillon });
  };
  const changer = (modif: Partial<FiltresDebogage>) => {
    const nouveau = { ...brouillon, ...modif };
    setBrouillon(nouveau);
    setFiltres(nouveau);
  };

  const agents = useMemo(() => {
    const noms = new Set([...(etat?.agents.map((a) => a.nom) ?? []), ...(resume?.agents ?? [])]);
    return [{ id: TOUS, libelle: "Tous les agents" }, ...[...noms].sort().map((a) => ({ id: a, libelle: a }))];
  }, [etat, resume]);
  const processus = [
    { id: TOUS, libelle: "Tous les processus" },
    ...(resume?.processus ?? []).map((p) => ({ id: p, libelle: p })),
  ];
  const composants = useMemo(
    () => [...(resume?.composants ?? []), ...(resume?.modules_spans ?? []).map((m) => `span.${m}`)],
    [resume],
  );
  const periode = brouillon.depuis || brouillon.jusqua ? "0" : String(brouillon.minutes ?? 60);
  const actifs = (["composant", "processus", "agent", "carte", "trace", "texte"] as const).filter((c) => filtres[c]);

  return (
    <>
      {resume ? (
        <p className="resume-niveaux">
          <span className="visuellement-cache">Entrées par niveau sur la période : </span>
          {NIVEAUX.map((n) => (
            <span key={n} className="resume-niveau">
              <Niveau nom={n} /> {resume.par_niveau[n] ?? 0}
            </span>
          ))}
        </p>
      ) : null}
      <form className="barre-outils filtres filtres-debogage" onSubmit={appliquer} aria-label="Filtres des journaux">
        <CheckboxGroup
          className="champ groupe-niveaux"
          value={brouillon.niveaux ?? [...NIVEAUX]}
          onChange={(v) => changer({ niveaux: v })}
        >
          <Label>Niveaux</Label>
          <div className="cases-niveaux">
            {NIVEAUX.map((n) => (
              <Checkbox key={n} value={n} className="case">
                <span className="case-boite" aria-hidden="true" />
                <span>{LIBELLES_NIVEAUX[n]}</span>
              </Checkbox>
            ))}
          </div>
        </CheckboxGroup>
        <Liste
          label="Période"
          options={PERIODES}
          valeur={periode}
          onChange={(v) =>
            v === "0"
              ? setBrouillon({
                  ...brouillon,
                  minutes: undefined,
                  depuis: brouillon.depuis || dateLocaleInput(new Date(Date.now() - 3_600_000)),
                })
              : changer({ minutes: Number(v), depuis: undefined, jusqua: undefined })
          }
        />
        {periode === "0" ? (
          <>
            <DateHeure label="Depuis" valeur={brouillon.depuis ?? ""} onChange={(v) => setBrouillon({ ...brouillon, depuis: v })} />
            <DateHeure label="Jusqu'à" valeur={brouillon.jusqua ?? ""} onChange={(v) => setBrouillon({ ...brouillon, jusqua: v })} />
          </>
        ) : null}
        <Liste label="Processus" options={processus} valeur={brouillon.processus ?? TOUS} onChange={(v) => changer({ processus: v || undefined })} />
        <Liste label="Agent" options={agents} valeur={brouillon.agent ?? TOUS} onChange={(v) => changer({ agent: v || undefined })} />
        <ChampSuggestions
          id="composants-connus"
          label="Composant"
          aide="Préfixe : « estran.api » couvre aussi « estran.api.vues »."
          valeur={brouillon.composant ?? ""}
          onChange={(v) => setBrouillon({ ...brouillon, composant: v })}
          suggestions={composants}
        />
        <ChampTexte label="Texte cherché" valeur={brouillon.texte ?? ""} onChange={(v) => setBrouillon({ ...brouillon, texte: v })} />
        <ChampTexte label="Carte" valeur={brouillon.carte ?? ""} onChange={(v) => setBrouillon({ ...brouillon, carte: v })} />
        <ChampTexte label="Trace" valeur={brouillon.trace ?? ""} onChange={(v) => setBrouillon({ ...brouillon, trace: v })} />
        <Switch className="interrupteur" isSelected={!!brouillon.spans} onChange={(v) => changer({ spans: v })}>
          <span className="interrupteur-piste" aria-hidden="true">
            <span className="interrupteur-curseur" />
          </span>
          <Label elementType="span">Inclure les spans</Label>
        </Switch>
        <Button type="submit" className="bouton">
          Appliquer
        </Button>
        {actifs.length ? (
          <Button
            className="bouton secondaire"
            onPress={() => setFiltres({ minutes: filtres.minutes, depuis: filtres.depuis, jusqua: filtres.jusqua, niveaux: filtres.niveaux, spans: filtres.spans })}
          >
            Effacer les filtres
          </Button>
        ) : null}
      </form>
      <div className="actions">
        <Switch className="interrupteur" isSelected={direct} onChange={setDirect} isDisabled={!!filtres.jusqua}>
          <span className="interrupteur-piste" aria-hidden="true">
            <span className="interrupteur-curseur" />
          </span>
          <Label elementType="span">Actualisation automatique</Label>
        </Switch>
        <a className="bouton secondaire" href={debogage.lienExport(filtres)} download>
          Exporter ces entrées (JSON Lines)
        </a>
      </div>
      {erreur ? (
        <p className="message erreur" role="alert">
          {erreur}
        </p>
      ) : null}
      {entrees === null ? (
        erreur ? null : <p>Chargement des journaux…</p>
      ) : entrees.length === 0 ? (
        <p>
          Aucune entrée pour ces filtres. Élargissez la période ou les niveaux, ou passez un composant en DEBUG
          dans <a href="#/debogage/niveaux">Niveaux</a>.
        </p>
      ) : (
        <>
          <div className="defilement" tabIndex={0} role="region" aria-labelledby="legende-debogage">
            <table className="tableau tableau-debogage">
              <caption id="legende-debogage">
                {entrees.length} entrées{complet ? "" : " (il y en a d'autres, plus anciennes)"}, de la plus récente à la plus ancienne
              </caption>
              <thead>
                <tr>
                  <th scope="col">Heure</th>
                  <th scope="col">Niveau</th>
                  <th scope="col">Processus</th>
                  <th scope="col">Composant</th>
                  <th scope="col">Message</th>
                </tr>
              </thead>
              <tbody>
                {entrees.map((e) => (
                  <tr key={e.id} className={e.niveau >= 40 ? "ligne-grave" : undefined}>
                    <td className="cellule-heure">{heure(e.instant)}</td>
                    <td>
                      <Niveau nom={e.nom_niveau} />
                    </td>
                    <td>{e.processus ?? (e.type === "span" ? "span" : "—")}</td>
                    <td>
                      <code>{e.composant}</code>
                    </td>
                    <td className="details-span">
                      {e.message}
                      {e.agent || e.carte ? (
                        <span className="petit attenue">
                          {" "}
                          ({[e.agent && `agent ${e.agent}`, e.carte && `carte ${e.carte}`].filter(Boolean).join(", ")})
                        </span>
                      ) : null}
                      <details className="detail-entree">
                        <summary>
                          {e.exception ? "Détails et pile d'appels" : "Détails"}
                          <span className="visuellement-cache"> de l'entrée de {heure(e.instant)}</span>
                        </summary>
                        <Detail entree={e} filtrer={(f) => changer(f)} />
                      </details>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!complet ? (
            <Button className="bouton secondaire" onPress={plusAnciennes} isDisabled={suite}>
              {suite ? "Chargement…" : "Afficher les entrées plus anciennes"}
            </Button>
          ) : null}
        </>
      )}
    </>
  );
}

function DateHeure(props: { label: string; valeur: string; onChange: (v: string) => void }) {
  return (
    <TextField className="champ" value={props.valeur} onChange={props.onChange} type="datetime-local">
      <Label>{props.label}</Label>
      <Input />
    </TextField>
  );
}

function Detail({ entree: e, filtrer }: { entree: Entree; filtrer: (f: Partial<FiltresDebogage>) => void }) {
  const attributs = Object.entries(e.attributs).filter(([, v]) => v !== null && v !== undefined && v !== "");
  return (
    <div className="contenu-detail">
      <dl className="details">
        <div>
          <dt>Instant (UTC)</dt>
          <dd>{e.instant}</dd>
        </div>
        <div>
          <dt>Composant</dt>
          <dd>
            <code>{e.composant}</code>
          </dd>
        </div>
        {e.processus ? (
          <div>
            <dt>Processus</dt>
            <dd>
              {e.processus}
              {e.pid ? ` (PID ${e.pid})` : ""}
            </dd>
          </div>
        ) : null}
        {e.source ? (
          <div>
            <dt>Source</dt>
            <dd>
              <code>{e.source}</code>
            </dd>
          </div>
        ) : null}
        {e.agent ? (
          <div>
            <dt>Agent</dt>
            <dd>{e.agent}</dd>
          </div>
        ) : null}
        {e.projet ? (
          <div>
            <dt>Projet</dt>
            <dd>{e.projet}</dd>
          </div>
        ) : null}
        {e.carte ? (
          <div>
            <dt>Carte</dt>
            <dd>
              <code>{e.carte}</code>
            </dd>
          </div>
        ) : null}
        {e.id_trace ? (
          <div>
            <dt>Trace</dt>
            <dd>
              <code>{e.id_trace}</code>
            </dd>
          </div>
        ) : null}
      </dl>
      <p className="petit">Message</p>
      <pre className="bloc-journal">{e.message}</pre>
      {e.exception ? (
        <>
          <p className="petit">Pile d'appels</p>
          <pre className="bloc-journal">{e.exception}</pre>
        </>
      ) : null}
      {attributs.length ? (
        <>
          <p className="petit">Attributs</p>
          <pre className="bloc-journal">{JSON.stringify(Object.fromEntries(attributs), null, 2)}</pre>
        </>
      ) : null}
      <div className="actions">
        {e.id_trace ? (
          <>
            <Button
              className="bouton secondaire"
              onPress={() =>
                filtrer({
                  trace: e.id_trace ?? undefined,
                  composant: undefined,
                  processus: undefined,
                  agent: undefined,
                  carte: undefined,
                  texte: undefined,
                  spans: true,
                  niveaux: [...NIVEAUX],
                })
              }
            >
              Tout ce qui touche cette trace
            </Button>
            <a className="bouton secondaire" href={`#/observation/trace/${encodeURIComponent(e.id_trace)}`}>
              Voir la cascade des spans
            </a>
          </>
        ) : null}
        <Button className="bouton secondaire" onPress={() => filtrer({ composant: e.composant })}>
          Filtrer sur ce composant
        </Button>
        {e.processus ? (
          <Button className="bouton secondaire" onPress={() => filtrer({ processus: e.processus ?? undefined })}>
            Filtrer sur ce processus
          </Button>
        ) : null}
      </div>
    </div>
  );
}

// --- Niveaux ---------------------------------------------------------------------------------

const DUREES = [
  { id: "15", libelle: "15 minutes" },
  { id: "60", libelle: "1 heure" },
  { id: "240", libelle: "4 heures" },
  { id: "1440", libelle: "24 heures" },
  { id: "0", libelle: "Sans limite" },
];

function VueNiveaux() {
  const [etat, setEtat] = useState<EtatNiveaux | null>(null);
  const [composants, setComposants] = useState<string[]>([]);
  const [erreur, setErreur] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [composant, setComposant] = useState("");
  const [niveau, setNiveau] = useState("DEBUG");
  const [duree, setDuree] = useState("60");

  const charger = useCallback(() => {
    debogage
      .niveaux()
      .then((r) => {
        setEtat(r);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);
  useEffect(() => {
    charger();
    debogage
      .resume(10080)
      .then((r) => setComposants(r.composants))
      .catch(() => undefined);
  }, [charger]);

  const appliquer = (e: FormEvent) => {
    e.preventDefault();
    const minutes = Number(duree);
    debogage
      .changerNiveau(composant.trim(), niveau, minutes)
      .then((r) => {
        setEtat(r);
        setErreur(null);
        const cible = composant.trim() || "tous les composants";
        setMessage(
          `${cible} : ${LIBELLES_NIVEAUX[niveau] ?? niveau}${minutes ? ` pendant ${DUREES.find((d) => d.id === duree)?.libelle}` : ", sans limite"}. Appliqué à tous les processus d'ici quelques secondes.`,
        );
      })
      .catch((err: Error) => setErreur(err.message));
  };
  const retirer = (c: string) =>
    debogage
      .retirerNiveau(c)
      .then((r) => {
        setEtat(r);
        setMessage(`${c || "Niveau global"} : retour à la configuration.`);
      })
      .catch((err: Error) => setErreur(err.message));

  return (
    <>
      <p>
        Passez un composant en DEBUG ou TRACE le temps de reproduire un problème : le changement touche tous les processus
        (superviseur, agents, interface, passerelle) sans redémarrage, puis expire. Les valeurs permanentes se règlent dans
        la section « journal » de <a href="#/configuration/estran">la configuration</a>.
      </p>
      <form className="barre-outils" onSubmit={appliquer} aria-label="Changer un niveau de journal">
        <ChampSuggestions
          id="composants-niveaux"
          label="Composant"
          aide="Vide : tous les composants. Exemples : estran.api, estran.superviseur, litellm."
          valeur={composant}
          onChange={setComposant}
          suggestions={composants}
        />
        <Liste label="Niveau" options={NIVEAUX.map((n) => ({ id: n, libelle: LIBELLES_NIVEAUX[n] ?? n }))} valeur={niveau} onChange={setNiveau} />
        <Liste label="Durée" options={DUREES} valeur={duree} onChange={setDuree} />
        <Button type="submit" className="bouton">
          Appliquer
        </Button>
      </form>
      <div role="status">{message ? <p className="message succes">{message}</p> : null}</div>
      {erreur ? (
        <p className="message erreur" role="alert">
          {erreur}
        </p>
      ) : null}
      {etat ? (
        <div className="defilement" tabIndex={0} role="region" aria-labelledby="legende-niveaux">
          <table className="tableau">
            <caption id="legende-niveaux">Niveaux en vigueur, du plus prioritaire au moins prioritaire</caption>
            <thead>
              <tr>
                <th scope="col">Composant</th>
                <th scope="col">Niveau</th>
                <th scope="col">Origine</th>
                <th scope="col">
                  <span className="visuellement-cache">Action</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {etat.surcharges.map((s) => (
                <tr key={`s-${s.composant}`}>
                  <td>
                    <code>{s.composant || "(tous)"}</code>
                  </td>
                  <td>
                    <Niveau nom={s.niveau} />
                  </td>
                  <td>Changé à chaud{s.expire_le ? `, jusqu'à ${heure(s.expire_le)}` : ", sans limite"}</td>
                  <td>
                    <Button className="bouton secondaire petit-bouton" onPress={() => void retirer(s.composant)}>
                      Revenir à la configuration
                      <span className="visuellement-cache"> pour {s.composant || "tous les composants"}</span>
                    </Button>
                  </td>
                </tr>
              ))}
              <tr>
                <td>
                  <code>(tous)</code>
                </td>
                <td>
                  <Niveau nom={etat.global} />
                </td>
                <td>Configuration</td>
                <td />
              </tr>
              {Object.entries(etat.configuration).map(([c, n]) => (
                <tr key={`c-${c}`}>
                  <td>
                    <code>{c}</code>
                  </td>
                  <td>
                    <Niveau nom={n} />
                  </td>
                  <td>Configuration</td>
                  <td />
                </tr>
              ))}
              {Object.entries(etat.tiers)
                .filter(([c]) => !(c in etat.configuration))
                .map(([c, n]) => (
                  <tr key={`t-${c}`}>
                    <td>
                      <code>{c}</code>
                    </td>
                    <td>
                      <Niveau nom={n} />
                    </td>
                    <td>Bibliothèque (défaut)</td>
                    <td />
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ) : erreur ? null : (
        <p>Chargement des niveaux…</p>
      )}
    </>
  );
}

// --- Fichiers --------------------------------------------------------------------------------

const LIGNES = [
  { id: "200", libelle: "200 dernières lignes" },
  { id: "500", libelle: "500 dernières lignes" },
  { id: "2000", libelle: "2 000 dernières lignes" },
  { id: "5000", libelle: "5 000 dernières lignes" },
];

const DESCRIPTIONS: Record<string, string> = {
  "superviseur.log": "Superviseur et interface servie par lui",
  "bureau.log": "Application de bureau (Tauri)",
  "coeur-sortie.log": "Sortie brute du cœur lancé par l'application de bureau",
  "interface.log": "Interface lancée seule",
  "passerelle.log": "Passerelle des modèles",
};

function description(nom: string): string {
  const base = nom.replace(/\.\d+$/, "");
  if (DESCRIPTIONS[base]) return DESCRIPTIONS[base] + (base !== nom ? " (ancien fichier)" : "");
  const agent = /^agent-(.+)\.log/.exec(base);
  if (agent) return `Agent ${agent[1]}` + (base !== nom ? " (ancien fichier)" : "");
  return "";
}

function VueFichiers() {
  const [fichiers, setFichiers] = useState<FichierJournal[] | null>(null);
  const [choisi, setChoisi] = useState<string | null>(null);
  const [lignes, setLignes] = useState("500");
  const [texte, setTexte] = useState("");
  const [filtre, setFiltre] = useState("");
  const [contenu, setContenu] = useState<ContenuFichier | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [direct, setDirect] = useState(false);
  const bas = useRef<HTMLPreElement>(null);

  useEffect(() => {
    debogage
      .fichiers()
      .then((r) => {
        setFichiers(r.fichiers);
        setChoisi((c) => c ?? r.fichiers.find((f) => f.nom === "superviseur.log")?.nom ?? r.fichiers[0]?.nom ?? null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  const lire = useCallback(() => {
    if (!choisi) return;
    debogage
      .fichier(choisi, Number(lignes), filtre)
      .then((r) => {
        setContenu(r);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [choisi, lignes, filtre]);
  useEffect(() => lire(), [lire]);
  useEffect(() => {
    if (!direct) return undefined;
    const minuterie = window.setInterval(lire, 5000);
    return () => window.clearInterval(minuterie);
  }, [direct, lire]);
  useEffect(() => {
    if (bas.current) bas.current.scrollTop = bas.current.scrollHeight;
  }, [contenu]);

  if (fichiers === null) return erreur ? <p className="message erreur" role="alert">{erreur}</p> : <p>Chargement des fichiers…</p>;
  if (fichiers.length === 0) return <p>Aucun fichier de journal pour l'instant.</p>;
  return (
    <>
      <p>
        Fichiers texte de <code>journaux/</code> dans le dossier de données : un par processus, plus ceux de l'application de
        bureau. Ils restent lisibles même quand la base ne l'est pas.
      </p>
      <form
        className="barre-outils"
        aria-label="Lecture d'un fichier de journal"
        onSubmit={(e) => {
          e.preventDefault();
          setFiltre(texte);
        }}
      >
        <Liste
          label="Fichier"
          options={fichiers.map((f) => ({
            id: f.nom,
            libelle: `${f.nom} (${taille(f.taille)})${description(f.nom) ? ` · ${description(f.nom)}` : ""}`,
          }))}
          valeur={choisi ?? ""}
          onChange={setChoisi}
        />
        <Liste label="Étendue" options={LIGNES} valeur={lignes} onChange={setLignes} />
        <ChampTexte label="Lignes contenant" valeur={texte} onChange={setTexte} />
        <Button type="submit" className="bouton">
          Filtrer
        </Button>
        <Button className="bouton secondaire" onPress={lire}>
          Relire
        </Button>
        <Switch className="interrupteur" isSelected={direct} onChange={setDirect}>
          <span className="interrupteur-piste" aria-hidden="true">
            <span className="interrupteur-curseur" />
          </span>
          <Label elementType="span">Suivre le fichier</Label>
        </Switch>
      </form>
      {erreur ? (
        <p className="message erreur" role="alert">
          {erreur}
        </p>
      ) : null}
      {contenu ? (
        <>
          <p className="petit attenue" id="legende-fichier">
            {contenu.nom} : {contenu.lignes.length} lignes affichées{contenu.tronque ? " (fin du fichier)" : ""}
            {filtre ? `, contenant « ${filtre} »` : ""}.
          </p>
          <pre ref={bas} className="bloc-journal fichier-journal" tabIndex={0} role="region" aria-labelledby="legende-fichier">
            {contenu.lignes.join("\n") || "(vide)"}
          </pre>
        </>
      ) : null}
    </>
  );
}
