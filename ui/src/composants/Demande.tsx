// Demande en langage courant (ADR 0059) : une seule zone de saisie, Estran propose l'agent et
// prépare la carte, le propriétaire change d'agent ou retouche la carte, puis l'envoie.
// Rien n'est créé avant « Envoyer ». Le focus suit les étapes (titre de la proposition, puis
// message de confirmation) et chaque étape est annoncée aux lecteurs d'écran (RGAA 7.5).

import { useEffect, useId, useRef, useState } from "react";
import {
  Button,
  Dialog,
  DialogTrigger,
  Form,
  Heading,
  Modal,
  ModalOverlay,
} from "react-aria-components";
import { api, apiDemandes, LIBELLES_ETATS_AGENT } from "../api";
import type { PropositionRepartition } from "../api";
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
  const [proposition, setProposition] = useState<PropositionRepartition | null>(null);
  const [agent, setAgent] = useState("");
  const [titre, setTitre] = useState("");
  const [projet, setProjet] = useState("");
  const [priorite, setPriorite] = useState("3");
  const [criteres, setCriteres] = useState("");
  const [creee, setCreee] = useState<Creee | null>(null);
  const titreProposition = useRef<HTMLHeadingElement>(null);
  const confirmation = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (proposition) titreProposition.current?.focus();
  }, [proposition]);
  useEffect(() => {
    if (creee) confirmation.current?.focus();
  }, [creee]);

  async function proposer() {
    setEnCours(true);
    setErreur(null);
    setCreee(null);
    try {
      const p = await apiDemandes.proposer(texte);
      setProposition(p);
      setAgent(p.agent);
      setTitre(p.carte.titre);
      setProjet(p.carte.projet);
      setPriorite(String(p.carte.priorite));
      setCriteres(p.carte.criteres.join("\n"));
      annoncer(`Proposition prête : agent ${p.agent}, carte « ${p.carte.titre} ».`);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  async function envoyer() {
    if (!proposition) return;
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
      setProposition(null);
      setTexte("");
      annoncer(`Carte « ${carte.titre} » envoyée à ${agent}.`);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  const candidat = proposition?.candidats.find((c) => c.nom === agent);

  return (
    <div className="zone-demande">
      {!proposition ? (
        <Form
          aria-label={props.titre ?? "Nouvelle demande"}
          onSubmit={(e) => {
            e.preventDefault();
            void proposer();
          }}
        >
          <ChampTexte
            label="Que voulez-vous confier à Estran ?"
            aide="Écrivez en langage courant. Estran choisit l'agent et prépare la carte ; vous relisez avant l'envoi. Écrivez @nom pour viser un agent précis."
            valeur={texte}
            onChange={setTexte}
            multiligne
            requis
            autoFocus={props.autoFocus}
          />
          <div className="actions">
            <Button type="submit" className="bouton" isDisabled={enCours}>
              {enCours ? "Préparation…" : "Préparer la demande"}
            </Button>
            <a href="#/kanban" className="petit">
              Formulaire détaillé (kanban)
            </a>
          </div>
        </Form>
      ) : (
        <Form
          aria-labelledby={`${ids}-proposition`}
          onSubmit={(e) => {
            e.preventDefault();
            void envoyer();
          }}
        >
          <h3 id={`${ids}-proposition`} ref={titreProposition} tabIndex={-1}>
            Proposition
          </h3>
          <blockquote className="demande-citee">{proposition.carte.description}</blockquote>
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
          <div className="actions">
            <Button type="submit" className="bouton" isDisabled={enCours}>
              Envoyer à {agent}
            </Button>
            <Button className="bouton secondaire" onPress={() => setProposition(null)}>
              Modifier la demande
            </Button>
          </div>
        </Form>
      )}
      {erreur ? <MessageErreur message={erreur} /> : null}
      {creee ? (
        <p className="message succes" ref={confirmation} tabIndex={-1}>
          Carte « {creee.titre} » envoyée à {creee.agent}.{" "}
          <a href={`#/kanban/${encodeURIComponent(creee.agent)}`}>Voir le kanban de {creee.agent}</a>
        </p>
      ) : null}
    </div>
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
