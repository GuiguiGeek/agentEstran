// Fil d'une conversation (ADR 0078) : les messages du propriétaire, les réponses d'Estran et
// chaque tâche confiée, suivie en direct (état, dernières actions, accords demandés,
// résultat). La zone de saisie reste en bas, comme dans une messagerie.
// Accessibilité : le fil est une liste ordonnée ; chaque message dit son auteur ; les
// changements d'état et les résultats sont annoncés poliment (RGAA 7.5).

import { useEffect, useId, useRef, useState } from "react";
import { Button, Checkbox, CheckboxGroup, Form, Label, TextArea, TextField } from "react-aria-components";
import { apiConversations, dateLisible } from "../api";
import type {
  ApprobationTache,
  EtapePlan,
  DetailConversation,
  EchangeConversation,
  PlanTache,
  ReglagesVoix,
  ResultatAction,
  SuiviTache,
} from "../api";
import {
  abonnerReglagesVoix,
  chargerReglagesVoix,
  lire,
  lireReglagesVoixCourants,
  syntheseDisponible,
} from "../voix";
import { useDirect } from "../direct";
import { CarteApprobation } from "./Approbation";
import { Liste } from "./Champs";
import { BoutonDictee, BoutonLecture } from "./Demande";
import { BoutonDetail } from "./DetailCarte";
import { MessageErreur } from "./Erreur";
import { ListeFichiers } from "./Fichiers";

const AUTO = "__auto__";

const LIBELLES_REPONSES: Record<string, string> = {
  approuvee: "approuvée",
  refusee: "refusée",
  modifiee: "modifiée",
  expiree: "expirée",
  repondue: "répondue",
};

/** Heure courte d'un message : « 22 h 10 » aujourd'hui, date complète sinon. */
export function heure(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  const aujourdhui = new Date();
  if (d.toDateString() === aujourdhui.toDateString()) {
    return `${d.getHours()} h ${String(d.getMinutes()).padStart(2, "0")}`;
  }
  return dateLisible(iso);
}

export function useReglagesVoix(): ReglagesVoix {
  const [voix, setVoix] = useState<ReglagesVoix>(lireReglagesVoixCourants);
  useEffect(() => {
    const desabonner = abonnerReglagesVoix(setVoix);
    void chargerReglagesVoix().then(setVoix);
    return desabonner;
  }, []);
  return voix;
}

/** Mode vocal (ADR 0074, 0078) : la dictée part seule et les réponses sont lues à voix haute.
 * Choix gardé pour la session du navigateur ; par défaut, le réglage « lecture automatique ». */
const CLE_VOCAL = "estran:conversation-vocale";

export function modeVocal(voix: ReglagesVoix): boolean {
  const choix = window.sessionStorage.getItem(CLE_VOCAL);
  return choix === null ? voix.lecture_auto : choix === "1";
}

/** Zone de saisie : message, agent (automatique par défaut), dictée, envoi. */
export function Saisie(props: {
  libelle: string;
  indication: string;
  envoyer: (texte: string, agent: string | null) => Promise<void>;
  autoFocus?: boolean;
}) {
  const { etat } = useDirect();
  const voix = useReglagesVoix();
  const [texte, setTexte] = useState("");
  const [agent, setAgent] = useState(AUTO);
  const [vocal, setVocalBrut] = useState<boolean | null>(null);
  const vocalActif = vocal ?? modeVocal(voix);
  const setVocal = (actif: boolean) => {
    window.sessionStorage.setItem(CLE_VOCAL, actif ? "1" : "0");
    setVocalBrut(actif);
  };
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const agents = etat?.agents.map((a) => a.nom) ?? [];

  async function soumettre(contenu = texte) {
    if (!contenu.trim() || enCours) return;
    setEnCours(true);
    setErreur(null);
    try {
      await props.envoyer(contenu.trim(), agent === AUTO ? null : agent);
      setTexte("");
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  return (
    <Form
      className="saisie-conversation"
      aria-label={props.libelle}
      onSubmit={(e) => {
        e.preventDefault();
        void soumettre();
      }}
    >
      <TextField
        className="champ"
        value={texte}
        onChange={setTexte}
        isRequired
        autoFocus={props.autoFocus}
        validationBehavior="aria"
      >
        <Label className="visuellement-cache">{props.libelle}</Label>
        <TextArea
          rows={3}
          placeholder={props.indication}
          onKeyDown={(e) => {
            // Ctrl+Entrée (ou Cmd+Entrée) envoie ; Entrée seule passe à la ligne.
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
              e.preventDefault();
              void soumettre();
            }
          }}
        />
      </TextField>
      <div className="saisie-pied">
        {agents.length > 1 ? (
          <Liste
            label="Agent"
            options={[{ id: AUTO, libelle: "Choisi par Estran" }, ...agents.map((a) => ({ id: a, libelle: a }))]}
            valeur={agent}
            onChange={setAgent}
          />
        ) : null}
        <div className="actions">
          <BoutonDictee
            reglages={voix}
            desactive={enCours}
            apres={(dicte) => {
              const complet = texte.trim() ? `${texte.trim()} ${dicte}` : dicte;
              setTexte(complet);
              if (vocalActif && complet) void soumettre(complet);
            }}
            erreur={setErreur}
          />
          <Button type="submit" className="bouton" isDisabled={enCours || !texte.trim()}>
            {enCours ? "Estran réfléchit…" : "Envoyer"}
          </Button>
        </div>
      </div>
      {syntheseDisponible() ? (
        <Checkbox className="case" isSelected={vocalActif} onChange={setVocal}>
          <span className="case-boite" aria-hidden="true" />
          <span>Conversation vocale : envoyer dès la fin de la dictée et lire les réponses</span>
        </Checkbox>
      ) : null}
      <p className="petit attenue">Ctrl+Entrée pour envoyer. @nom confie la demande à un agent précis.</p>
      {erreur ? <MessageErreur message={erreur} /> : null}
    </Form>
  );
}

/** Le fil : un élément de liste par message. */
export function Fil(props: {
  detail: DetailConversation;
  maj: (d: DetailConversation) => void;
  recharger: () => void;
}) {
  const { detail } = props;
  return (
    <ol className="fil" aria-label="Échanges">
      {detail.echanges.map((e) => (
        <li key={e.id} className={`echange echange-${e.auteur === "proprietaire" ? "vous" : "estran"}`}>
          <Echange
            echange={e}
            conversation={detail.conversation.id}
            maj={props.maj}
            recharger={props.recharger}
          />
        </li>
      ))}
    </ol>
  );
}

function Auteur({ echange, precision }: { echange: EchangeConversation; precision?: string }) {
  return (
    <p className="echange-auteur petit">
      <strong>{echange.auteur === "proprietaire" ? "Vous" : "Estran"}</strong>
      <span className="attenue">
        {" "}
        · {heure(echange.cree_le)}
        {precision ? ` · ${precision}` : ""}
      </span>
    </p>
  );
}

function Echange(props: {
  echange: EchangeConversation;
  conversation: string;
  maj: (d: DetailConversation) => void;
  recharger: () => void;
}) {
  const e = props.echange;
  if (e.nature === "texte") {
    return (
      <>
        <Auteur echange={e} precision={e.donnees.agent ? `pour ${e.donnees.agent}` : undefined} />
        <p className="bulle texte-preserve">{e.texte}</p>
      </>
    );
  }
  if (e.nature === "transmis") {
    return (
      <>
        <Auteur echange={e} />
        <p>{e.texte}</p>
      </>
    );
  }
  if (e.nature === "bilan") {
    return (
      <>
        <Auteur echange={e} />
        <p>{e.texte}</p>
        <ul className="liste-actions">
          {(e.donnees.resultats ?? []).map((r: ResultatAction, i: number) => (
            <li key={i} className={`message ${r.ok ? "succes" : "erreur"}`}>
              {r.ok ? "Fait : " : "Échec : "}
              {r.message}
            </li>
          ))}
        </ul>
      </>
    );
  }
  if (e.nature === "reponse") {
    const actions = e.donnees.actions ?? [];
    return (
      <>
        <Auteur echange={e} />
        {e.texte ? (
          <p className={e.donnees.erreur ? "message erreur" : "texte-preserve"}>{e.texte}</p>
        ) : null}
        {actions.length && !e.donnees.faites ? (
          <ActionsProposees echange={e} conversation={props.conversation} maj={props.maj} />
        ) : null}
      </>
    );
  }
  return <Tache {...props} />;
}

/** Actions proposées par une réponse : cochées si faisables, faites après validation. */
function ActionsProposees(props: {
  echange: EchangeConversation;
  conversation: string;
  maj: (d: DetailConversation) => void;
}) {
  const { annoncer } = useDirect();
  const ids = useId();
  const actions = props.echange.donnees.actions ?? [];
  const [cochees, setCochees] = useState<string[]>(() => actions.flatMap((a, i) => (a.erreur ? [] : [String(i)])));
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  async function faire() {
    setEnCours(true);
    setErreur(null);
    try {
      const choisies = cochees.map((i) => actions[Number(i)]!);
      const d = await apiConversations.faireActions(
        props.conversation,
        props.echange.id,
        choisies.map((a) => ({ action: a.action, parametres: a.parametres })),
      );
      props.maj(d);
      const bilan = d.echanges[d.echanges.length - 1];
      annoncer(bilan?.texte ?? "Actions faites.");
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  return (
    <section aria-labelledby={`${ids}-titre`} className="bloc-demande">
      <h3 id={`${ids}-titre`}>Actions proposées</h3>
      <Form
        aria-label="Actions proposées"
        onSubmit={(ev) => {
          ev.preventDefault();
          void faire();
        }}
      >
        <CheckboxGroup value={cochees} onChange={setCochees} className="champ">
          <Label>Cochez celles à faire. Rien n'est fait avant votre validation.</Label>
          <ul className="liste-actions">
            {actions.map((a, i) => (
              <li key={i}>
                <Checkbox className="case" value={String(i)} isDisabled={Boolean(a.erreur)}>
                  <span className="case-boite" aria-hidden="true" />
                  <span>
                    {a.description}
                    {a.sensible ? <span className="bloc petit">Attention : action difficile à défaire.</span> : null}
                    {a.erreur ? <span className="bloc petit">Impossible : {a.erreur}</span> : null}
                  </span>
                </Checkbox>
              </li>
            ))}
          </ul>
        </CheckboxGroup>
        {erreur ? <MessageErreur message={erreur} /> : null}
        <div className="actions">
          <Button type="submit" className="bouton" isDisabled={enCours || cochees.length === 0}>
            {cochees.length > 1 ? `Faire les ${cochees.length} actions cochées` : "Faire l'action cochée"}
          </Button>
        </div>
      </Form>
    </section>
  );
}

function presentation(e: EchangeConversation): string {
  const d = e.donnees;
  if (d.origine === "planification") return "Tâche planifiée lancée.";
  if (d.origine === "kanban") return `Tâche créée depuis les travaux de ${e.agent}.`;
  return d.decideur === "proprietaire" ? `Confiée à ${e.agent}, à votre demande.` : `Je confie cette demande à ${e.agent}.`;
}

/** Une tâche confiée : présentation, choix d'un autre agent, puis suivi en direct. */
function Tache(props: {
  echange: EchangeConversation;
  conversation: string;
  maj: (d: DetailConversation) => void;
  recharger: () => void;
}) {
  const e = props.echange;
  const suivi = e.tache;
  return (
    <>
      <Auteur echange={e} />
      <p>
        {presentation(e)}
        {e.donnees.motif && e.donnees.decideur !== "proprietaire" ? (
          <span className="petit attenue"> {e.donnees.motif}</span>
        ) : null}
      </p>
      {e.donnees.remplace ? (
        <p className="petit attenue">Remplace la tâche d'abord confiée à {e.donnees.remplace.agent}, annulée.</p>
      ) : null}
      {suivi && !suivi.introuvable && suivi.carte.etat === "a_faire" && e.donnees.origine === "conversation" ? (
        <ChangerAgent echange={e} conversation={props.conversation} maj={props.maj} />
      ) : null}
      {!suivi || suivi.introuvable ? (
        <p className="petit attenue">Cette tâche n'existe plus (agent supprimé ?).</p>
      ) : (
        <SuiviTacheVue agent={e.agent ?? ""} suivi={suivi} recharger={props.recharger} />
      )}
    </>
  );
}

function ChangerAgent(props: {
  echange: EchangeConversation;
  conversation: string;
  maj: (d: DetailConversation) => void;
}) {
  const { etat, annoncer } = useDirect();
  const [ouvert, setOuvert] = useState(false);
  const [agent, setAgent] = useState(props.echange.agent ?? "");
  const [erreur, setErreur] = useState<string | null>(null);
  const agents = etat?.agents.map((a) => a.nom) ?? [];
  if (agents.length < 2) return null;
  if (!ouvert) {
    return (
      <Button className="bouton lien-bouton" onPress={() => setOuvert(true)}>
        Choisir un autre agent
      </Button>
    );
  }
  return (
    <Form
      className="changer-agent"
      aria-label="Choisir un autre agent"
      onSubmit={(ev) => {
        ev.preventDefault();
        apiConversations
          .changerAgent(props.conversation, props.echange.id, agent)
          .then((d) => {
            props.maj(d);
            setOuvert(false);
            annoncer(`Tâche confiée à ${agent}.`);
          })
          .catch((err: Error) => setErreur(err.message));
      }}
    >
      <Liste label="Agent" options={agents.map((a) => ({ id: a, libelle: a }))} valeur={agent} onChange={setAgent} />
      <div className="actions">
        <Button type="submit" className="bouton petit-bouton">
          Confier à {agent}
        </Button>
        <Button className="bouton secondaire petit-bouton" onPress={() => setOuvert(false)}>
          Annuler
        </Button>
      </div>
      {erreur ? <MessageErreur message={erreur} /> : null}
    </Form>
  );
}

const CLASSES_ETATS: Record<string, string> = {
  a_faire: "info",
  en_cours: "info",
  en_validation: "info",
  en_attente_approbation: "alerte",
  termine: "succes",
  bloque: "erreur",
  annule: "attenue",
};

const LIBELLES_ETAPES: Record<EtapePlan["statut"], string> = {
  a_faire: "à faire",
  en_cours: "en cours",
  fait: "fait",
};
const SYMBOLES_ETAPES: Record<EtapePlan["statut"], string> = { a_faire: "○", en_cours: "◐", fait: "✓" };

/** Plan coché et mémo que l'agent tient pendant la tâche (ADR 0087). */
function PlanTacheVue({ plan, ouvert }: { plan: PlanTache; ouvert: boolean }) {
  const faites = plan.etapes.filter((e) => e.statut === "fait").length;
  return (
    <details className="suivi-plan" open={ouvert}>
      <summary>
        Plan de l'agent{plan.etapes.length ? ` (${faites} sur ${plan.etapes.length} faites)` : ""}
      </summary>
      {plan.etapes.length ? (
        <ol className="petit liste-plan">
          {plan.etapes.map((e, i) => (
            <li key={i} className={`etape-${e.statut}`}>
              <span aria-hidden="true">{SYMBOLES_ETAPES[e.statut] ?? "○"} </span>
              {e.titre}
              <span className="attenue"> · {LIBELLES_ETAPES[e.statut] ?? e.statut}</span>
            </li>
          ))}
        </ol>
      ) : null}
      {plan.memo ? (
        <div className="petit">
          <h4>Mémo</h4>
          <p className="texte-preserve">{plan.memo}</p>
        </div>
      ) : null}
    </details>
  );
}

function SuiviTacheVue({ agent, suivi, recharger }: { agent: string; suivi: SuiviTache; recharger: () => void }) {
  const ids = useId();
  const voix = useReglagesVoix();
  const [copie, setCopie] = useState(false);
  const carte = suivi.carte;
  const enAttente = suivi.approbations.filter((a) => !a.reponse);
  const tranchees = suivi.approbations.filter((a) => a.reponse);
  const tentatives = suivi.boucles.length;
  return (
    <section aria-labelledby={`${ids}-titre`} className="suivi-tache">
      <div className="suivi-entete">
        <h3 id={`${ids}-titre`}>{carte.titre}</h3>
        <span className={`pastille ${CLASSES_ETATS[carte.etat] ?? "attenue"}`}>{suivi.libelle_etat}</span>
      </div>
      <p className="petit attenue">
        {agent} · {carte.projet}
        {tentatives > 1 ? ` · ${tentatives} tentatives` : ""}
        {suivi.nb_actions ? ` · ${suivi.nb_actions} action${suivi.nb_actions > 1 ? "s" : ""}` : ""}
      </p>
      {carte.etat === "a_faire" ? <p className="petit">L'agent n'a pas encore commencé.</p> : null}
      {carte.motif && (carte.etat === "bloque" || carte.etat === "annule") ? (
        <p className="message alerte">Motif : {carte.motif}</p>
      ) : null}
      {suivi.plan ? <PlanTacheVue plan={suivi.plan} ouvert={suivi.en_cours} /> : null}
      {suivi.actions.length && !suivi.livrable ? (
        <details className="suivi-actions" open={suivi.en_cours}>
          <summary>Dernières actions</summary>
          <ul className="petit">
            {suivi.actions.map((a, i) => (
              <li key={i}>
                {a.outil} · {a.statut}
                {a.date ? ` · ${heure(a.date)}` : ""}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {suivi.notifications.length ? (
        <ul className="liste-notifications" aria-label={`Messages de l'agent pour « ${carte.titre} »`}>
          {suivi.notifications.map((n, i) => (
            <li key={i} className="texte-preserve">
              <span className="petit attenue">Message de {agent} · </span>
              {n.texte}
            </li>
          ))}
        </ul>
      ) : null}
      {enAttente.map((a) => (
        <CarteApprobation
          key={a.id}
          demande={versDemande(a)}
          titre={
            a.nature === "question"
              ? `${agent} vous pose une question`
              : `${agent} demande votre accord : ${a.outil ?? a.nature}`
          }
          niveau={4}
          apres={recharger}
        />
      ))}
      {tranchees.length ? (
        <ul className="petit attenue liste-tranchees">
          {tranchees.map((a) => (
            <li key={a.id}>
              {a.nature === "question" ? (
                <>
                  Question « {a.raison} » : {LIBELLES_REPONSES[a.reponse ?? ""] ?? a.reponse}
                  {a.repondu_le ? ` le ${dateLisible(a.repondu_le)}` : ""}
                  {a.commentaire ? ` (réponse : ${a.commentaire})` : ""}
                </>
              ) : (
                <>
                  Accord pour {a.outil ?? a.nature} : {LIBELLES_REPONSES[a.reponse ?? ""] ?? a.reponse}
                  {a.repondu_le ? ` le ${dateLisible(a.repondu_le)}` : ""}
                  {a.commentaire ? ` (consigne : ${a.commentaire})` : ""}
                </>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      {suivi.livrable ? (
        <div className="livrable">
          <h4>Résultat</h4>
          <p className="texte-preserve">{suivi.livrable}</p>
        </div>
      ) : carte.etat === "termine" ? (
        <p className="petit">Terminée sans résultat écrit : voir le détail.</p>
      ) : null}
      {suivi.fichiers.length ? (
        <div className="suivi-fichiers">
          <h4>Fichiers produits ({suivi.fichiers.length})</h4>
          <ListeFichiers agent={agent} carte={carte.id} fichiers={suivi.fichiers} />
        </div>
      ) : null}
      <div className="actions">
        {suivi.livrable ? (
          <Button
            className="bouton secondaire petit-bouton"
            onPress={() => {
              void navigator.clipboard?.writeText(suivi.livrable).then(() => setCopie(true));
            }}
          >
            {copie ? "Copié" : "Copier le résultat"}
          </Button>
        ) : null}
        {suivi.livrable && syntheseDisponible() ? <BoutonLecture texte={suivi.livrable} reglages={voix} /> : null}
        <BoutonDetail agent={agent} carte={carte.id} titre={carte.titre} />
      </div>
    </section>
  );
}

function versDemande(a: ApprobationTache) {
  return {
    id: a.id,
    nature: a.nature,
    parametres: a.parametres,
    outil: a.outil,
    categories: a.categories,
    raison: a.raison,
    consequences: a.consequences,
    cout_estime: a.cout_estime,
    expiration: a.expiration,
  };
}

/** Annonces polies des changements d'une conversation : état des tâches, nouveaux messages. */
export function useAnnoncesConversation(detail: DetailConversation | null): void {
  const { annoncer } = useDirect();
  const voix = useReglagesVoix();
  const vus = useRef<{ id: string; etats: Map<string, string>; messages: number } | null>(null);
  useEffect(() => {
    if (!detail) return;
    const etats = new Map<string, string>();
    for (const e of detail.echanges) if (e.tache && !e.tache.introuvable) etats.set(e.id, e.tache.carte.etat);
    const avant = vus.current;
    vus.current = { id: detail.conversation.id, etats, messages: detail.echanges.length };
    if (!avant || avant.id !== detail.conversation.id) return;
    const annonces: string[] = [];
    const aLire: string[] = [];
    for (const e of detail.echanges) {
      const t = e.tache;
      if (!t || t.introuvable) continue;
      const precedent = avant.etats.get(e.id);
      if (precedent && precedent !== t.carte.etat) {
        annonces.push(`« ${t.carte.titre} » : ${t.libelle_etat}.${t.carte.etat === "termine" && t.livrable ? " Résultat disponible." : ""}`);
        aLire.push(t.carte.etat === "termine" && t.livrable ? `Résultat de « ${t.carte.titre} » : ${t.livrable}` : annonces[annonces.length - 1]!);
      }
    }
    const nouveaux = detail.echanges.slice(avant.messages).filter((e) => e.auteur === "estran");
    for (const e of nouveaux) {
      if (e.nature === "tache") annonces.push(presentation(e));
      else if (e.texte) annonces.push(`Estran : ${e.texte}`);
      else continue;
      aLire.push(annonces[annonces.length - 1]!.replace(/^Estran : /, ""));
    }
    if (!annonces.length) return;
    annoncer(annonces.join(" "));
    if (modeVocal(voix) && syntheseDisponible()) void lire(aLire.join(" "), voix);
  }, [detail, annoncer, voix]);
}
