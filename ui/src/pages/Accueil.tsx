// Accueil conversationnel (ADR 0078) : on écrit une demande, Estran répond dans un fil, et
// chaque tâche confiée y est suivie jusqu'à son résultat, comme dans une messagerie.
// « / » : nouvelle conversation et ce qui attend une réponse ; « /conversation/<id> » : le fil ;
// « /conversations » : toutes les conversations, avec recherche.

import { useCallback, useEffect, useState } from "react";
import { Button, Checkbox, Dialog, DialogTrigger, Form, Heading, Modal, ModalOverlay, SearchField, Input, Label } from "react-aria-components";
import { apiConversations, signalerConversations } from "../api";
import type { DetailConversation, ResumeConversation } from "../api";
import { ChampTexte } from "../composants/Champs";
import { Fil, heure, Saisie, useAnnoncesConversation } from "../composants/Conversation";
import { MessageErreur } from "../composants/Erreur";
import { useDirect } from "../direct";
import { useFrequence } from "../frequences";
import { useTitrePage } from "../titre";
import { AvertissementsSuperviseur, EnAttente } from "./Agents";

export function PageAccueil() {
  return (
    <>
      <AvertissementsSuperviseur />
      <section aria-labelledby="titre-nouvelle" className="carte-surface nouvelle-conversation">
        <h2 id="titre-nouvelle">Que voulez-vous confier à Estran ?</h2>
        <p className="petit attenue">
          Une question, un travail pour un agent ou un changement (« crée une tâche chaque lundi à 9 h… »).
          Estran répond ici et suit chaque tâche jusqu'à son résultat.
        </p>
        <Saisie
          libelle="Nouvelle demande"
          indication="Écrivez votre demande…"
          envoyer={async (texte, agent) => {
            const d = await apiConversations.ouvrir(texte, agent);
            signalerConversations();
            window.location.hash = `#/conversation/${encodeURIComponent(d.conversation.id)}`;
          }}
        />
      </section>
      <EnAttente />
    </>
  );
}

/** « /conversation/<id> » ou « /conversation/de-carte/<agent>/<carte> » (lien du kanban). */
export function PageConversation({ chemin }: { chemin: string }) {
  const morceaux = chemin.split("/").slice(2).map(decodeURIComponent);
  if (morceaux[0] === "de-carte") return <VersConversationDeCarte agent={morceaux[1] ?? ""} carte={morceaux[2] ?? ""} />;
  return <ConversationOuverte key={morceaux[0]} id={morceaux[0] ?? ""} />;
}

function VersConversationDeCarte({ agent, carte }: { agent: string; carte: string }) {
  const [erreur, setErreur] = useState<string | null>(null);
  useEffect(() => {
    apiConversations
      .deCarte(agent, carte)
      .then((r) => window.location.replace(`#/conversation/${encodeURIComponent(r.id)}`))
      .catch((e: Error) => setErreur(e.message));
  }, [agent, carte]);
  return erreur ? <MessageErreur message={erreur} /> : <p>Ouverture de la conversation…</p>;
}

function ConversationOuverte({ id }: { id: string }) {
  const { ecouter, annoncer } = useDirect();
  const [detail, setDetail] = useState<DetailConversation | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  useTitrePage(detail?.conversation.titre);
  useAnnoncesConversation(detail);

  const charger = useCallback(() => {
    apiConversations
      .lire(id)
      .then((d) => {
        setDetail(d);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [id]);

  // Actualisation : à chaque changement d'un kanban, et régulièrement tant qu'une tâche tourne
  // (actions, accords demandés et livrables ne passent pas tous par le kanban).
  useEffect(charger, [charger]);
  useEffect(() => ecouter({ kanban: () => charger() }), [ecouter, charger]);
  const periode = useFrequence("agents_s");
  const actif = detail?.echanges.some((e) => e.tache?.en_cours || e.tache?.carte?.etat === "a_faire") ?? false;
  useEffect(() => {
    if (!actif) return;
    const minuterie = window.setInterval(charger, periode);
    return () => window.clearInterval(minuterie);
  }, [actif, charger, periode]);

  if (erreur && !detail) return <MessageErreur message={erreur} />;
  if (!detail) return <p>Chargement de la conversation…</p>;
  const c = detail.conversation;
  const taches = detail.echanges.filter((e) => e.nature === "tache").length;

  return (
    <div className="conversation">
      <div className="conversation-entete">
        <p className="petit attenue">
          Commencée {heure(c.cree_le).includes("h") ? `à ${heure(c.cree_le)}` : `le ${heure(c.cree_le)}`}
          {taches ? ` · ${taches} tâche${taches > 1 ? "s" : ""}` : ""}
          {c.archivee ? " · archivée" : ""}
        </p>
        <div className="actions">
          <a className="bouton secondaire petit-bouton" href="#/kanban">
            Travaux en cours
          </a>
          <Renommer
            titre={c.titre}
            renommer={async (titre) => {
              setDetail(await apiConversations.modifier(c.id, { titre }));
              signalerConversations();
              annoncer(`Conversation renommée « ${titre} ».`);
            }}
          />
          <Button
            className="bouton secondaire petit-bouton"
            onPress={() => {
              apiConversations
                .modifier(c.id, { archivee: !c.archivee })
                .then((d) => {
                  setDetail(d);
                  signalerConversations();
                  annoncer(d.conversation.archivee ? "Conversation archivée." : "Conversation désarchivée.");
                })
                .catch((e: Error) => setErreur(e.message));
            }}
          >
            {c.archivee ? "Désarchiver" : "Archiver"}
          </Button>
        </div>
      </div>
      {erreur ? <MessageErreur message={erreur} /> : null}
      <Fil detail={detail} maj={setDetail} recharger={charger} />
      <div className="saisie-collee">
        <Saisie
          libelle="Répondre à Estran"
          indication="Répondez ou demandez autre chose…"
          envoyer={async (texte, agent) => {
            setDetail(await apiConversations.envoyer(c.id, texte, agent));
            signalerConversations();
          }}
        />
      </div>
    </div>
  );
}

function Renommer({ titre, renommer }: { titre: string; renommer: (t: string) => Promise<void> }) {
  const [valeur, setValeur] = useState(titre);
  const [erreur, setErreur] = useState<string | null>(null);
  return (
    <DialogTrigger onOpenChange={(ouvert) => (ouvert ? setValeur(titre) : undefined)}>
      <Button className="bouton secondaire petit-bouton">Renommer</Button>
      <ModalOverlay className="voile" isDismissable>
        <Modal className="fenetre">
          <Dialog>
            {({ close }) => (
              <Form
                onSubmit={(e) => {
                  e.preventDefault();
                  renommer(valeur.trim())
                    .then(close)
                    .catch((err: Error) => setErreur(err.message));
                }}
              >
                <Heading slot="title">Renommer la conversation</Heading>
                <ChampTexte label="Titre" valeur={valeur} onChange={setValeur} requis autoFocus />
                {erreur ? <MessageErreur message={erreur} /> : null}
                <div className="actions">
                  <Button type="submit" className="bouton">
                    Enregistrer
                  </Button>
                  <Button className="bouton secondaire" onPress={close}>
                    Annuler
                  </Button>
                </div>
              </Form>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </DialogTrigger>
  );
}

/** Ce que la liste dit de l'état d'une conversation. */
export function etatConversation(c: ResumeConversation): string {
  if (c.accords_attendus) return c.accords_attendus > 1 ? `${c.accords_attendus} accords attendus` : "Attend votre accord";
  if (c.libelle_etat) return c.libelle_etat;
  return c.origine === "planification" ? "Tâche planifiée" : "Réponse";
}

/** « /conversations » et « /conversations/recherche/<texte> ». */
export function PageConversations({ chemin }: { chemin: string }) {
  const { ecouter } = useDirect();
  const initiale = chemin.startsWith("/conversations/recherche/")
    ? decodeURIComponent(chemin.slice("/conversations/recherche/".length))
    : "";
  const [recherche, setRecherche] = useState(initiale);
  const [archivees, setArchivees] = useState(false);
  const [liste, setListe] = useState<ResumeConversation[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  useEffect(() => setRecherche(initiale), [initiale]);

  const charger = useCallback(() => {
    apiConversations
      .lister(recherche, 200, archivees)
      .then((r) => {
        setListe(r.conversations);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [recherche, archivees]);
  useEffect(() => {
    const minuterie = window.setTimeout(charger, 250);
    return () => window.clearTimeout(minuterie);
  }, [charger]);
  useEffect(() => ecouter({ kanban: () => charger() }), [ecouter, charger]);

  return (
    <>
      <div className="barre-outils">
        <SearchField className="champ" value={recherche} onChange={setRecherche}>
          <Label>Rechercher (titre, demandes, réponses)</Label>
          <Input />
        </SearchField>
        <Checkbox className="case" isSelected={archivees} onChange={setArchivees}>
          <span className="case-boite" aria-hidden="true" />
          <span>Inclure les conversations archivées</span>
        </Checkbox>
        <a className="bouton petit-bouton" href="#/">
          Nouvelle conversation
        </a>
      </div>
      {erreur ? <MessageErreur message={erreur} /> : null}
      {!liste ? (
        <p>Chargement…</p>
      ) : liste.length === 0 ? (
        <p role="status">{recherche ? "Aucune conversation ne correspond." : "Aucune conversation pour l'instant."}</p>
      ) : (
        <>
          <p role="status" className="petit attenue">
            {liste.length} conversation{liste.length > 1 ? "s" : ""}
          </p>
          <ul className="liste-conversations">
            {liste.map((c) => (
              <li key={c.id}>
                <a href={`#/conversation/${encodeURIComponent(c.id)}`}>{c.titre}</a>
                <span className="petit attenue">
                  {" "}
                  · {etatConversation(c)} · {heure(c.modifie_le)}
                  {c.archivee ? " · archivée" : ""}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
