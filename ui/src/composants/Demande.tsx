// Demande en langage courant (ADR 0059, 0061, 0062) : une seule zone de saisie. Estran répond, propose
// de confier le travail à un agent (carte pré-remplie, agent modifiable) et propose des actions
// sur l'installation (tâche planifiée, agent, source, réglage…), chacune décrite en clair.
// Rien n'est exécuté sans accord : on envoie la carte, on coche les actions à faire.
// Le focus suit les étapes (titre du résultat, puis bilan) et chaque étape est annoncée
// aux lecteurs d'écran (RGAA 7.5). On peut aussi dicter sa demande et écouter la réponse
// (mode conversation), sans rien envoyer sur Internet quand un serveur Whisper local est réglé.

import { useEffect, useId, useRef, useState } from "react";
import {
  Button,
  Checkbox,
  CheckboxGroup,
  Dialog,
  DialogTrigger,
  Form,
  Heading,
  Label,
  Modal,
  ModalOverlay,
  ToggleButton,
} from "react-aria-components";
import { api, apiDemandes, LIBELLES_ETATS_AGENT } from "../api";
import type { PropositionRepartition, ReglagesVoix, ReponseDemande, ResultatAction } from "../api";
import {
  abonnerReglagesVoix,
  arreterLecture,
  chargerReglagesVoix,
  commencerDictee,
  lire,
  lireReglagesVoixCourants,
  modeDictee,
  syntheseDisponible,
} from "../voix";
import type { Dictee } from "../voix";
import { useDirect } from "../direct";
import { ChampTexte, Liste } from "./Champs";
import { MessageErreur } from "./Erreur";

const PRIORITES = [1, 2, 3, 4, 5].map((p) => ({
  id: String(p),
  libelle: p === 1 ? "1 (la plus haute)" : p === 5 ? "5 (la plus basse)" : String(p),
}));

type Creee = { agent: string; titre: string };

export function ZoneDemande(props: { autoFocus?: boolean; titre?: string }) {
  const { annoncer } = useDirect();
  const ids = useId();
  const [texte, setTexte] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [resultat, setResultat] = useState<ReponseDemande | null>(null);
  const [voix, setVoix] = useState<ReglagesVoix>(lireReglagesVoixCourants);
  const [conversation, setConversationBrut] = useState(false);
  const conversationChoisie = useRef(false);
  const setConversation = (actif: boolean) => {
    conversationChoisie.current = true;
    setConversationBrut(actif);
  };
  const titreResultat = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const appliquer = (r: ReglagesVoix) => {
      setVoix(r);
      if (!conversationChoisie.current) setConversationBrut(r.lecture_auto);
    };
    const desabonner = abonnerReglagesVoix(appliquer);
    void chargerReglagesVoix().then(appliquer);
    return () => {
      desabonner();
      arreterLecture();
    };
  }, []);

  useEffect(() => {
    if (resultat) titreResultat.current?.focus();
  }, [resultat]);

  async function demander(dicte?: string) {
    const contenu = dicte ?? texte;
    setEnCours(true);
    setErreur(null);
    try {
      const r = await apiDemandes.demander(contenu);
      setResultat(r);
      if (conversation) void lire(texteALire(r), voix);
      const n = r.actions.length;
      const morceaux = [
        r.reponse,
        r.proposition ? `Agent proposé : ${r.proposition.agent}.` : "",
        n ? `${n} action${n > 1 ? "s" : ""} proposée${n > 1 ? "s" : ""}.` : "",
      ].filter(Boolean);
      annoncer(morceaux.join(" ") || "Réponse prête.");
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  if (!resultat) {
    return (
      <div className="zone-demande">
        <Form
          aria-label={props.titre ?? "Nouvelle demande"}
          onSubmit={(e) => {
            e.preventDefault();
            void demander();
          }}
        >
          <ChampTexte
            label="Que voulez-vous confier à Estran ?"
            aide="Écrivez en langage courant : un travail pour un agent, une question, ou un changement (« crée une tâche chaque lundi à 9 h… », « ajoute le dossier Documents aux sources »). Estran propose, vous validez avant toute action. @nom vise un agent précis."
            valeur={texte}
            onChange={setTexte}
            multiligne
            requis
            autoFocus={props.autoFocus}
          />
          <div className="actions">
            <Button type="submit" className="bouton" isDisabled={enCours}>
              {enCours ? "Estran réfléchit…" : "Envoyer la demande"}
            </Button>
            <BoutonDictee
              reglages={voix}
              desactive={enCours}
              apres={(dicte) => {
                const complet = texte.trim() ? `${texte.trim()} ${dicte}` : dicte;
                setTexte(complet);
                if (conversation && complet) void demander(complet);
              }}
              erreur={setErreur}
            />
            {syntheseDisponible() ? (
              <Checkbox className="case" isSelected={conversation} onChange={setConversation}>
                <span className="case-boite" aria-hidden="true" />
                <span>Conversation : envoyer dès la fin de la dictée et lire les réponses</span>
              </Checkbox>
            ) : null}
            <a href="#/kanban" className="petit">
              Formulaire détaillé (kanban)
            </a>
          </div>
        </Form>
        {erreur ? <MessageErreur message={erreur} /> : null}
      </div>
    );
  }

  const vide = !resultat.reponse && !resultat.proposition && !resultat.actions.length;
  return (
    <div className="zone-demande">
      <h3 id={`${ids}-resultat`} ref={titreResultat} tabIndex={-1}>
        Réponse d'Estran
      </h3>
      <p className="petit attenue">Votre demande :</p>
      <blockquote className="demande-citee">{texte}</blockquote>
      {resultat.reponse ? <p className="reponse-estran">{resultat.reponse}</p> : null}
      {syntheseDisponible() && !vide ? <BoutonLecture texte={texteALire(resultat)} reglages={voix} /> : null}
      {resultat.proposition ? <Confier proposition={resultat.proposition} /> : null}
      {resultat.actions.length ? <Actions resultat={resultat} /> : null}
      {vide ? <p>Estran n'a rien à proposer pour cette demande. Reformulez-la ou précisez-la.</p> : null}
      <div className="actions">
        <Button className="bouton secondaire" onPress={() => setResultat(null)}>
          Modifier la demande
        </Button>
        <Button
          className="bouton secondaire"
          onPress={() => {
            setTexte("");
            setResultat(null);
          }}
        >
          Nouvelle demande
        </Button>
      </div>
    </div>
  );
}

/** Ce que la lecture à voix haute dit d'une réponse. */
export function texteALire(r: ReponseDemande): string {
  const morceaux = [r.reponse];
  if (r.proposition) morceaux.push(`Je propose de confier « ${r.proposition.carte.titre} » à ${r.proposition.agent}.`);
  const faisables = r.actions.filter((a) => !a.erreur);
  if (faisables.length) morceaux.push(`Actions proposées : ${faisables.map((a) => a.description).join(" ")}`);
  return morceaux.filter(Boolean).join(" ");
}

/** Dictée : un appui pour parler, un second pour arrêter ; le texte rejoint la demande. */
export function BoutonDictee(props: {
  reglages: ReglagesVoix;
  desactive: boolean;
  apres: (texte: string) => void;
  erreur: (message: string | null) => void;
}) {
  const { annoncer } = useDirect();
  const [dictee, setDictee] = useState<Dictee | null>(null);
  const [transcription, setTranscription] = useState(false);
  const mode = modeDictee(props.reglages);
  if (mode === "aucun") return null;

  async function basculer(actif: boolean) {
    props.erreur(null);
    if (actif) {
      try {
        arreterLecture();
        setDictee(await commencerDictee(props.reglages));
        annoncer("Je vous écoute. Appuyez de nouveau pour terminer.");
      } catch (e) {
        props.erreur(`Micro indisponible : ${(e as Error).message}`);
      }
      return;
    }
    if (!dictee) return;
    setDictee(null);
    setTranscription(true);
    try {
      const texte = await dictee.arreter();
      annoncer(texte ? `Transcrit : ${texte}` : "Je n'ai rien entendu.");
      if (texte) props.apres(texte);
    } catch (e) {
      props.erreur((e as Error).message);
    } finally {
      setTranscription(false);
    }
  }

  return (
    <ToggleButton
      className="bouton secondaire"
      isSelected={dictee !== null}
      isDisabled={props.desactive || transcription}
      onChange={(actif) => void basculer(actif)}
    >
      {transcription ? "Transcription…" : dictee ? "Terminer la dictée" : "Dicter"}
    </ToggleButton>
  );
}

export function BoutonLecture({ texte, reglages }: { texte: string; reglages: ReglagesVoix }) {
  const [enLecture, setEnLecture] = useState(false);
  return (
    <div className="actions">
      <ToggleButton
        className="bouton secondaire petit-bouton"
        isSelected={enLecture}
        onChange={(actif) => {
          if (!actif) {
            arreterLecture();
            setEnLecture(false);
            return;
          }
          setEnLecture(true);
          void lire(texte, reglages).finally(() => setEnLecture(false));
        }}
      >
        {enLecture ? "Arrêter la lecture" : "Écouter la réponse"}
      </ToggleButton>
    </div>
  );
}

/** Carte proposée pour un agent : agent modifiable, champs retouchables, puis envoi. */
function Confier({ proposition }: { proposition: PropositionRepartition }) {
  const { annoncer } = useDirect();
  const ids = useId();
  const [agent, setAgent] = useState(proposition.agent);
  const [titre, setTitre] = useState(proposition.carte.titre);
  const [projet, setProjet] = useState(proposition.carte.projet);
  const [priorite, setPriorite] = useState(String(proposition.carte.priorite));
  const [criteres, setCriteres] = useState(proposition.carte.criteres.join("\n"));
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [creee, setCreee] = useState<Creee | null>(null);
  const confirmation = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (creee) confirmation.current?.focus();
  }, [creee]);

  async function envoyer() {
    setEnCours(true);
    setErreur(null);
    try {
      const carte = await api.creerCarte(agent, {
        projet: projet.trim(),
        titre: titre.trim(),
        description: proposition.carte.description,
        priorite: Number(priorite),
        criteres: criteres.split("\n"),
      });
      setCreee({ agent, titre: carte.titre });
      annoncer(`Carte « ${carte.titre} » envoyée à ${agent}.`);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  if (creee) {
    return (
      <p className="message succes" ref={confirmation} tabIndex={-1}>
        Carte « {creee.titre} » envoyée à {creee.agent}.{" "}
        <a href={`#/kanban/${encodeURIComponent(creee.agent)}`}>Voir le kanban de {creee.agent}</a>
      </p>
    );
  }

  const candidat = proposition.candidats.find((c) => c.nom === agent);
  return (
    <section aria-labelledby={`${ids}-confier`} className="bloc-demande">
      <h4 id={`${ids}-confier`}>Confier à un agent</h4>
      <Form
        aria-label="Confier à un agent"
        onSubmit={(e) => {
          e.preventDefault();
          void envoyer();
        }}
      >
        <Liste
          label="Agent"
          options={proposition.candidats.map((c) => ({
            id: c.nom,
            libelle: `${c.nom}${c.titre ? ` · ${c.titre}` : ""} (${LIBELLES_ETATS_AGENT[c.etat] ?? c.etat})`,
          }))}
          valeur={agent}
          onChange={setAgent}
          aide={
            agent === proposition.agent
              ? proposition.decideur === "modele"
                ? `Proposé par le modèle de répartition : ${proposition.motif}`
                : `Proposé : ${proposition.motif}`
              : `Vous avez remplacé ${proposition.agent} par ${agent}.`
          }
        />
        {candidat?.description ? <p className="petit attenue">{candidat.description}</p> : null}
        <ChampTexte label="Titre de la carte" valeur={titre} onChange={setTitre} requis />
        <ChampTexte label="Projet" valeur={projet} onChange={setProjet} requis />
        <Liste label="Priorité" options={PRIORITES} valeur={priorite} onChange={setPriorite} />
        <ChampTexte
          label="Critères d'acceptation"
          aide="Un critère par ligne ; facultatif."
          valeur={criteres}
          onChange={setCriteres}
          multiligne
        />
        {erreur ? <MessageErreur message={erreur} /> : null}
        <div className="actions">
          <Button type="submit" className="bouton" isDisabled={enCours}>
            Envoyer à {agent}
          </Button>
        </div>
      </Form>
    </section>
  );
}

/** Actions proposées : chacune décrite, cochée si faisable ; exécution des cochées. */
function Actions({ resultat }: { resultat: ReponseDemande }) {
  const { annoncer } = useDirect();
  const ids = useId();
  const [cochees, setCochees] = useState<string[]>(() =>
    resultat.actions.flatMap((a, i) => (a.erreur ? [] : [String(i)])),
  );
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [bilan, setBilan] = useState<ResultatAction[] | null>(null);
  const titreBilan = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (bilan) titreBilan.current?.focus();
  }, [bilan]);

  async function executer() {
    setEnCours(true);
    setErreur(null);
    try {
      const choisies = cochees.map((i) => resultat.actions[Number(i)]!);
      const r = await apiDemandes.executer(choisies.map((a) => ({ action: a.action, parametres: a.parametres })));
      setBilan(r.resultats);
      const faites = r.resultats.filter((x) => x.ok).length;
      annoncer(`${faites} action${faites > 1 ? "s" : ""} faite${faites > 1 ? "s" : ""} sur ${r.resultats.length}.`);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  if (bilan) {
    return (
      <section aria-labelledby={`${ids}-bilan`} className="bloc-demande">
        <h4 id={`${ids}-bilan`} ref={titreBilan} tabIndex={-1}>
          Actions faites
        </h4>
        <ul className="liste-actions">
          {bilan.map((r, i) => (
            <li key={i} className={`message ${r.ok ? "succes" : "erreur"}`}>
              {r.ok ? "Fait : " : "Échec : "}
              {r.message}
            </li>
          ))}
        </ul>
      </section>
    );
  }

  return (
    <section aria-labelledby={`${ids}-actions`} className="bloc-demande">
      <h4 id={`${ids}-actions`}>Actions proposées</h4>
      <Form
        aria-label="Actions proposées"
        onSubmit={(e) => {
          e.preventDefault();
          void executer();
        }}
      >
        <CheckboxGroup value={cochees} onChange={setCochees} className="champ">
          <Label>Cochez celles à faire. Rien n'est fait avant votre validation.</Label>
          <ul className="liste-actions">
            {resultat.actions.map((a, i) => (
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

/** Bouton de l'en-tête : la zone de demande dans une fenêtre, depuis n'importe quelle page. */
export function BoutonDemande() {
  return (
    <DialogTrigger>
      <Button className="bouton petit-bouton">Nouvelle demande</Button>
      <ModalOverlay className="voile" isDismissable>
        <Modal className="fenetre">
          <Dialog>
            {({ close }) => (
              <>
                <Heading slot="title">Nouvelle demande</Heading>
                <ZoneDemande autoFocus />
                <div className="actions">
                  <Button className="bouton secondaire" onPress={close}>
                    Fermer
                  </Button>
                </div>
              </>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </DialogTrigger>
  );
}
