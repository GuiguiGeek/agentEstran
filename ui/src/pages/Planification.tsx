// Tâches planifiées (étape 4.6, EF-PLA-01, EF-BUD-05 ; ADR 0072) : ce que fait chaque tâche,
// dit en clair (carte créée, consignes, critères, agent, quand), fiche détaillée, création,
// modification, activation et suppression. Les définitions viennent de planification.yaml ;
// l'état (prochaine, dernière, coût) vient du superviseur quand il tourne.
//
// Routes : #/planification, #/planification/nouvelle, #/planification/<nom>.

import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Checkbox, Form } from "react-aria-components";
import { api, apiTaches, dateLisible } from "../api";
import type { Declencheur, DefinitionTache } from "../api";
import { useDirect } from "../direct";
import { ChampTexte, Choix, Liste } from "../composants/Champs";
import { BoutonSuppression } from "../composants/Confirmation";
import { MessageErreur } from "../composants/Erreur";
import { SaisieHoraire } from "../composants/Horaire";
import { useFrequence } from "../frequences";
import { decrireCron, decrireDuree } from "../presentation/horaire";

const LIBELLES_TYPE: Record<string, string> = {
  cron: "Horaire régulier",
  intervalle: "Intervalle",
  manuel: "À la demande seulement",
  fichier: "Changement de fichier",
  webhook: "Appel web (webhook)",
  message: "Message reçu",
  github: "Issue GitHub",
};

/** Quand la tâche se lance, en français courant. */
export function quandEnClair(d: DefinitionTache): string {
  if (d.type === "cron" && d.cron) return decrireCron(d.cron, d.fuseau);
  if (d.type === "intervalle" && d.intervalle) return `Toutes les ${decrireDuree(d.intervalle)}`;
  if (d.type === "manuel") return "Seulement quand vous la déclenchez";
  if (d.type === "fichier") return `Quand un fichier change dans ${String((d.chemins as string[] | undefined)?.join(", ") ?? "")}`;
  if (d.type === "webhook") return "Quand un service externe appelle son adresse web";
  if (d.type === "message") return `Quand un message contient « ${String(d.motif ?? "")} »`;
  if (d.type === "github") return `Quand une issue étiquetée « ${String(d.etiquette ?? "estran")} » arrive sur ${String(d.depot ?? "GitHub")}`;
  return LIBELLES_TYPE[d.type] ?? d.type;
}

type Donnees = {
  definitions: Record<string, DefinitionTache>;
  etats: Record<string, Declencheur>;
  superviseur: boolean;
};

function useTaches() {
  const [donnees, setDonnees] = useState<Donnees | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const charger = useCallback(() => {
    void Promise.allSettled([apiTaches.definitions(), api.planification()]).then(([defs, etat]) => {
      if (defs.status === "rejected") {
        setErreur((defs.reason as Error).message);
        return;
      }
      const etats: Record<string, Declencheur> = {};
      const superviseur = etat.status === "fulfilled" && etat.value.disponible;
      if (etat.status === "fulfilled") for (const d of etat.value.declencheurs) etats[d.nom] = d;
      setDonnees({ definitions: defs.value.declencheurs, etats, superviseur });
      setErreur(null);
    });
  }, []);
  const periode = useFrequence("planification_s");
  useEffect(() => {
    charger();
    const minuterie = window.setInterval(charger, periode);
    return () => window.clearInterval(minuterie);
  }, [charger, periode]);
  return { donnees, erreur, charger };
}

export function titrePlanification(chemin: string): string {
  const nom = decodeURIComponent(chemin.split("/")[2] ?? "");
  if (!nom) return "Tâches planifiées";
  return nom === "nouvelle" ? "Nouvelle tâche planifiée" : `Tâche planifiée : ${nom}`;
}

export function PagePlanification({ chemin = "/planification" }: { chemin?: string }) {
  const { donnees, erreur, charger } = useTaches();
  const nom = decodeURIComponent(chemin.split("/")[2] ?? "");

  if (donnees === null) {
    return erreur ? <MessageErreur message={erreur} /> : <p>Chargement des tâches planifiées…</p>;
  }
  if (nom === "nouvelle") {
    return (
      <FormulaireTache
        apres={(n) => {
          charger();
          window.location.hash = `#/planification/${encodeURIComponent(n)}`;
        }}
      />
    );
  }
  if (nom) {
    const definition = donnees.definitions[nom];
    if (!definition) {
      return (
        <p>
          Cette tâche n'existe pas ou plus. <a href="#/planification">Revenir aux tâches planifiées</a>.
        </p>
      );
    }
    return (
      <FicheTache
        nom={nom}
        definition={definition}
        etat={donnees.etats[nom]}
        superviseur={donnees.superviseur}
        recharger={charger}
      />
    );
  }
  return <ListeTaches donnees={donnees} erreur={erreur} />;
}

function ListeTaches({ donnees, erreur }: { donnees: Donnees; erreur: string | null }) {
  const noms = Object.keys(donnees.definitions);
  return (
    <>
      <div className="barre-outils">
        <a className="bouton" href="#/planification/nouvelle">
          Nouvelle tâche planifiée
        </a>
      </div>
      <p className="petit attenue">
        Chaque tâche crée, au moment prévu, une carte dans le kanban de son agent. Ouvrez une tâche pour voir
        exactement ce qu'elle demandera.
      </p>
      {!donnees.superviseur ? (
        <p className="message info">
          Le superviseur est arrêté : les tâches ne se lancent pas et les prochaines exécutions sont inconnues.
        </p>
      ) : null}
      {erreur ? <MessageErreur message={erreur} /> : null}
      {noms.length === 0 ? (
        <p>Aucune tâche planifiée.</p>
      ) : (
        <ul className="liste-taches" aria-label="Tâches planifiées">
          {noms.map((nom) => {
            const d = donnees.definitions[nom]!;
            const etat = donnees.etats[nom];
            const actif = d.actif !== false;
            return (
              <li key={nom} className="carte-surface fiche-tache">
                <h2>
                  <a href={`#/planification/${encodeURIComponent(nom)}`}>{nom}</a>{" "}
                  <span className={`pastille ${actif ? "succes" : "attenue"}`}>{actif ? "active" : "désactivée"}</span>
                </h2>
                <p>
                  <strong>Crée la carte</strong> « {d.carte.titre} » pour <strong>{d.agent}</strong> (projet{" "}
                  {d.carte.projet}).
                </p>
                {d.carte.description ? <p className="attenue">{d.carte.description}</p> : null}
                <p className="petit">
                  {quandEnClair(d)}
                  {actif && etat?.prochaine ? ` · prochaine fois : ${dateLisible(etat.prochaine)}` : ""}
                  {!actif ? " · ne se lance pas tant qu'elle est désactivée" : ""}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

function FicheTache(props: {
  nom: string;
  definition: DefinitionTache;
  etat?: Declencheur;
  superviseur: boolean;
  recharger: () => void;
}) {
  const { annoncer } = useDirect();
  const { nom, definition: d, etat } = props;
  const [edition, setEdition] = useState(false);
  const [retour, setRetour] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const actif = d.actif !== false;

  async function agir(action: () => Promise<unknown>, texte: string) {
    setErreur(null);
    try {
      await action();
      setRetour(texte);
      annoncer(texte);
      props.recharger();
    } catch (e) {
      setErreur((e as Error).message);
    }
  }

  if (edition) {
    return (
      <FormulaireTache
        nom={nom}
        initiale={d}
        annuler={() => setEdition(false)}
        apres={() => {
          setEdition(false);
          setRetour("Tâche enregistrée.");
          annoncer("Tâche enregistrée.");
          props.recharger();
        }}
      />
    );
  }

  return (
    <>
      <p>
        <a href="#/planification">Toutes les tâches planifiées</a>
      </p>
      {retour ? (
        <p className="message succes" role="status">
          {retour}
        </p>
      ) : null}
      {erreur ? <MessageErreur message={erreur} /> : null}
      <section className="carte-surface" aria-labelledby="ce-que-fait">
        <h2 id="ce-que-fait">Ce que fait cette tâche</h2>
        <p>
          {actif ? "" : "Elle est désactivée : rien ne se passe tant qu'elle ne l'est pas. "}
          {actif ? "Au" : "Une fois activée, au"} moment prévu, elle crée une carte dans le kanban de{" "}
          <strong>{d.agent}</strong>, qui l'exécute avec les consignes ci-dessous.
        </p>
        <dl className="details">
          <div>
            <dt>Carte créée</dt>
            <dd>« {d.carte.titre} »</dd>
          </div>
          <div>
            <dt>Consignes données à l'agent</dt>
            <dd className="texte-long">{d.carte.description || "Aucune consigne : seul le titre guide l'agent."}</dd>
          </div>
          <div>
            <dt>Critères d'acceptation</dt>
            <dd>
              {d.carte.criteres?.length ? (
                <ul>
                  {d.carte.criteres.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              ) : (
                "Aucun"
              )}
            </dd>
          </div>
          <div>
            <dt>Agent et projet</dt>
            <dd>
              {d.agent} · projet {d.carte.projet} · priorité {d.carte.priorite ?? 3}
            </dd>
          </div>
          {d.carte.echeance ? (
            <div>
              <dt>À rendre sous</dt>
              <dd>{decrireDuree(d.carte.echeance)}</dd>
            </div>
          ) : null}
          <div>
            <dt>Quand</dt>
            <dd>{quandEnClair(d)}</dd>
          </div>
          <div>
            <dt>Prochaine fois</dt>
            <dd>
              {!actif
                ? "Jamais : tâche désactivée"
                : !props.superviseur
                  ? "Inconnue : superviseur arrêté"
                  : etat?.prochaine
                    ? dateLisible(etat.prochaine)
                    : "Sur événement"}
            </dd>
          </div>
        </dl>
        {d.carte.titre.includes("{") || (d.carte.description ?? "").includes("{") ? (
          <p className="petit attenue">
            Les mots entre accolades sont remplacés au lancement : {"{date}"} par la date du jour, {"{heure}"} par
            l'heure, {"{declencheur}"} par le nom de la tâche.
          </p>
        ) : null}
        <div className="actions">
          <Button className="bouton" onPress={() => setEdition(true)}>
            Modifier
          </Button>
          <Button
            className="bouton secondaire"
            onPress={() =>
              void agir(
                () => apiTaches.activer(nom, !actif),
                actif ? `Tâche « ${nom} » désactivée.` : `Tâche « ${nom} » activée.`,
              )
            }
          >
            {actif ? "Désactiver" : "Activer"}
          </Button>
          {props.superviseur ? (
            <Button
              className="bouton secondaire"
              onPress={() =>
                void agir(
                  () => api.declencher(nom),
                  `« ${nom} » déclenchée : la carte sera créée au prochain tour du planificateur.`,
                )
              }
            >
              Lancer maintenant
            </Button>
          ) : null}
          <BoutonSuppression
            libelle="Supprimer"
            cible={`la tâche « ${nom} »`}
            consequence="Elle ne créera plus de carte. Les cartes déjà créées restent dans le kanban."
            onConfirmer={async () => {
              await apiTaches.supprimer(nom);
              annoncer(`Tâche « ${nom} » supprimée.`);
              props.recharger();
              window.location.hash = "#/planification";
            }}
          />
        </div>
      </section>
      <details className="carte-surface">
        <summary>Détails techniques</summary>
        <dl className="details">
          <div>
            <dt>Type</dt>
            <dd>
              {LIBELLES_TYPE[d.type] ?? d.type}
              {d.cron ? ` (cron « ${d.cron} »)` : ""}
            </dd>
          </div>
          {etat ? (
            <>
              <div>
                <dt>Dernière fois</dt>
                <dd>
                  {dateLisible(etat.derniere)} ({etat.declenchements} lancement{etat.declenchements > 1 ? "s" : ""}
                  {etat.ignores ? `, ${etat.ignores} ignoré${etat.ignores > 1 ? "s" : ""}` : ""})
                </dd>
              </div>
              <div>
                <dt>Coût estimé</dt>
                <dd>{etat.resume_cout}</dd>
              </div>
            </>
          ) : null}
          <div>
            <dt>Fichier</dt>
            <dd>
              <code>config/planification.yaml</code>, aussi modifiable dans{" "}
              <a href="#/configuration/planification">Configuration</a>
            </dd>
          </div>
        </dl>
      </details>
    </>
  );
}

const TYPES_SIMPLES = ["cron", "intervalle", "manuel"];
const PRIORITES = [1, 2, 3, 4, 5].map((p) => ({
  id: String(p),
  libelle: p === 1 ? "1 (la plus haute)" : p === 5 ? "5 (la plus basse)" : String(p),
}));

function FormulaireTache(props: {
  nom?: string;
  initiale?: DefinitionTache;
  apres: (nom: string) => void;
  annuler?: () => void;
}) {
  const { etat } = useDirect();
  const agents = etat?.agents.map((a) => a.nom) ?? [];
  const i = props.initiale;
  const fuseauLocal = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const [nom, setNom] = useState(props.nom ?? "");
  const [titre, setTitre] = useState(i?.carte.titre ?? "");
  const [consignes, setConsignes] = useState(i?.carte.description ?? "");
  const [criteres, setCriteres] = useState((i?.carte.criteres ?? []).join("\n"));
  const [agent, setAgent] = useState(i?.agent ?? agents[0] ?? "principal");
  const [projet, setProjet] = useState(i?.carte.projet ?? "");
  const [priorite, setPriorite] = useState(String(i?.carte.priorite ?? 3));
  const [echeance, setEcheance] = useState(i?.carte.echeance ?? "");
  const [type, setType] = useState(i?.type ?? "cron");
  const [cron, setCron] = useState(i?.cron ?? "");
  const [intervalle, setIntervalle] = useState(i?.intervalle ?? "1j");
  const [actif, setActif] = useState(i ? i.actif !== false : true);
  const [erreur, setErreur] = useState<string | null>(null);
  const premier = useRef<HTMLDivElement>(null);
  const avance = !TYPES_SIMPLES.includes(type);

  async function enregistrer() {
    setErreur(null);
    const base: DefinitionTache = { ...(i ?? { type, agent, carte: { projet, titre } }) };
    const definition: DefinitionTache = {
      ...base,
      type,
      agent,
      actif,
      carte: {
        ...(i?.carte ?? {}),
        projet: projet.trim(),
        titre: titre.trim(),
        description: consignes,
        priorite: Number(priorite),
        criteres: criteres.split("\n").map((c) => c.trim()).filter(Boolean),
        echeance: echeance.trim() || null,
      },
    };
    if (type === "cron") {
      definition.cron = cron;
      definition.fuseau = i?.fuseau ?? fuseauLocal;
      delete definition.intervalle;
    } else if (type === "intervalle") {
      definition.intervalle = intervalle.trim();
      delete definition.cron;
      delete definition.fuseau;
    } else if (type === "manuel") {
      delete definition.cron;
      delete definition.fuseau;
      delete definition.intervalle;
    }
    if (!definition.carte.echeance) delete definition.carte.echeance;
    try {
      if (props.nom) await apiTaches.modifier(props.nom, definition);
      else await apiTaches.creer(nom.trim(), definition);
      props.apres(props.nom ?? nom.trim());
    } catch (e) {
      setErreur((e as Error).message);
      premier.current?.focus();
    }
  }

  return (
    <Form
      className="formulaire-tache"
      aria-label={props.nom ? `Modifier la tâche ${props.nom}` : "Nouvelle tâche planifiée"}
      onSubmit={(e) => {
        e.preventDefault();
        void enregistrer();
      }}
    >
      <p className="petit attenue">Les champs marqués d'un astérisque sont obligatoires.</p>
      <div ref={premier} tabIndex={-1}>
        {erreur ? <MessageErreur message={erreur} /> : null}
      </div>
      {!props.nom ? (
        <ChampTexte
          label="Nom de la tâche"
          aide="Minuscules, chiffres et tirets, par exemple « bilan-du-soir »."
          valeur={nom}
          onChange={setNom}
          requis
        />
      ) : null}
      <fieldset className="groupe-config">
        <legend>Ce que l'agent devra faire</legend>
        <ChampTexte
          label="Titre de la carte"
          aide="{date} et {heure} sont remplacés au lancement, par exemple « Revue du {date} »."
          valeur={titre}
          onChange={setTitre}
          requis
        />
        <ChampTexte
          label="Consignes"
          aide="Ce que l'agent doit faire, en langage courant."
          valeur={consignes}
          onChange={setConsignes}
          multiligne
        />
        <ChampTexte
          label="Critères d'acceptation"
          aide="Un critère par ligne ; facultatif."
          valeur={criteres}
          onChange={setCriteres}
          multiligne
        />
        <Liste
          label="Agent"
          options={(agents.includes(agent) ? agents : [agent, ...agents]).map((a) => ({ id: a, libelle: a }))}
          valeur={agent}
          onChange={setAgent}
        />
        <ChampTexte label="Projet" valeur={projet} onChange={setProjet} requis />
        <Liste label="Priorité" options={PRIORITES} valeur={priorite} onChange={setPriorite} />
        <ChampTexte
          label="À rendre sous"
          aide="Délai après la création, par exemple « 4h » ou « 1j » ; vide : pas de délai."
          valeur={echeance}
          onChange={setEcheance}
        />
      </fieldset>
      <fieldset className="groupe-config">
        <legend>Quand</legend>
        {avance ? (
          <p className="message info">
            Type « {LIBELLES_TYPE[type] ?? type} » : son déclenchement se règle dans{" "}
            <a href="#/configuration/planification">Configuration</a>. Le reste se modifie ici.
          </p>
        ) : (
          <>
            <Choix
              label="Lancement"
              options={[
                { id: "cron", libelle: "Certains jours, à heure fixe" },
                { id: "intervalle", libelle: "À intervalle régulier" },
                { id: "manuel", libelle: "Seulement quand je la lance" },
              ]}
              valeur={type}
              onChange={setType}
            />
            {type === "cron" ? <SaisieHoraire valeur={cron} onChange={setCron} fuseau={i?.fuseau ?? fuseauLocal} /> : null}
            {type === "intervalle" ? (
              <ChampTexte
                label="Toutes les"
                aide="Par exemple « 30m », « 6h » ou « 1j » ; une minute au moins."
                valeur={intervalle}
                onChange={setIntervalle}
                requis
              />
            ) : null}
          </>
        )}
        <Checkbox className="case" isSelected={actif} onChange={setActif}>
          <span className="case-boite" aria-hidden="true" />
          <span>Active (décochée, la tâche ne se lance jamais)</span>
        </Checkbox>
      </fieldset>
      <div className="actions">
        <Button type="submit" className="bouton">
          {props.nom ? "Enregistrer" : "Créer la tâche"}
        </Button>
        {props.annuler ? (
          <Button className="bouton secondaire" onPress={props.annuler}>
            Annuler
          </Button>
        ) : (
          <a className="bouton secondaire" href="#/planification">
            Annuler
          </a>
        )}
      </div>
    </Form>
  );
}
