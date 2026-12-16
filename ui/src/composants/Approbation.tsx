// Demande d'approbation d'un agent : ce qu'il veut faire, les conséquences, puis Approuver
// ou Refuser, avec une consigne facultative remise au modèle en cas de refus. Utilisée dans
// « En attente de vous » et dans le fil des conversations (ADR 0078). Une question de l'agent
// (nature « question », ADR 0092) se règle par une réponse écrite : l'agent continue sans
// attendre et reçoit la réponse comme un message.

import { useId, useState } from "react";
import { Button } from "react-aria-components";
import { api, dateLisible, montant } from "../api";
import { useDirect } from "../direct";
import { ChampTexte } from "./Champs";
import { MessageErreur } from "./Erreur";

export const LIBELLES_CATEGORIES: Record<string, string> = {
  lecture: "lecture",
  ecriture: "écriture",
  modification_fichiers: "modification de fichiers",
  suppression: "suppression",
  execution: "exécution",
  reseau: "réseau",
  envoi_externe: "envoi externe",
  publication: "publication",
  depense: "dépense",
  identifiants: "identifiants",
};

/** Ce qu'engage la réponse à une question (ADR 0089, 0092). */
export const LIBELLES_ENGAGEMENTS: Record<string, string> = {
  echeance: "date ou échéance promise",
  montant: "chiffre ou budget engagé",
  promesse: "promesse ou contrat",
  avis_personne: "avis sur une personne",
  irreversible: "décision irréversible",
  arbitrage: "choix à arbitrer",
};

export type DemandeAAccorder = {
  id: string;
  nature: string;
  parametres?: Record<string, unknown> | null;
  outil: string | null;
  categories: string[] | null;
  raison: string;
  consequences: string;
  cout_estime: number | null;
  expiration: string | null;
};

/** Une demande à trancher. ``titre`` nomme la tâche (lecteurs d'écran, boutons). */
export function CarteApprobation(props: {
  demande: DemandeAAccorder;
  titre: string;
  niveau?: 3 | 4;
  apres?: (texte: string) => void;
}) {
  const { annoncer } = useDirect();
  const ids = useId();
  const d = props.demande;
  const [consigne, setConsigne] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  async function repondre(reponse: "approuvee" | "refusee") {
    setEnCours(true);
    setErreur(null);
    try {
      // La consigne n'accompagne que le refus : elle est remise au modèle avec le refus.
      const r = await api.repondreApprobation(d.id, reponse, reponse === "refusee" ? consigne.trim() : "");
      const texte = `Demande « ${props.titre} » ${reponse === "approuvee" ? "approuvée" : "refusée"}${
        r.agent_reveille ? " ; l'agent reprend la carte." : "."
      }`;
      annoncer(texte);
      props.apres?.(texte);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  const Titre = props.niveau === 4 ? "h4" : "h3";
  if (d.nature === "question") return <CarteQuestion {...props} />;
  return (
    <article aria-labelledby={`${ids}-titre`} className="approbation">
      <Titre id={`${ids}-titre`}>{props.titre}</Titre>
      <p>{d.raison || "Aucune raison donnée."}</p>
      <p className="petit attenue">
        {d.outil ? `Outil ${d.outil}` : d.nature}
        {d.categories?.length ? ` · ${d.categories.map((c) => LIBELLES_CATEGORIES[c] ?? c).join(", ")}` : ""}
        {d.cout_estime !== null ? ` · coût estimé ${montant(d.cout_estime)} $` : ""}
        {d.expiration ? ` · expire le ${dateLisible(d.expiration)}` : ""}
      </p>
      {d.consequences ? <p className="petit">Conséquences : {d.consequences}</p> : null}
      <ChampTexte
        label="Consigne pour l'agent en cas de refus (facultatif)"
        name={`consigne-${d.id}`}
        valeur={consigne}
        onChange={setConsigne}
        aide="Remise au modèle avec le refus, par exemple : « écris plutôt dans le dossier notes »."
        multiligne
      />
      {erreur ? <MessageErreur message={erreur} /> : null}
      <div className="actions">
        <Button className="bouton" isDisabled={enCours} onPress={() => void repondre("approuvee")}>
          Approuver<span className="visuellement-cache"> « {props.titre} »</span>
        </Button>
        <Button className="bouton secondaire" isDisabled={enCours} onPress={() => void repondre("refusee")}>
          Refuser<span className="visuellement-cache"> « {props.titre} »</span>
        </Button>
      </div>
    </article>
  );
}

/** Question non bloquante d'un agent : réponse écrite, remise à l'agent qui continue. */
function CarteQuestion(props: {
  demande: DemandeAAccorder;
  titre: string;
  niveau?: 3 | 4;
  apres?: (texte: string) => void;
}) {
  const { annoncer } = useDirect();
  const ids = useId();
  const d = props.demande;
  const [reponse, setReponse] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const categorie = String(d.parametres?.categorie ?? "");

  async function envoyer() {
    if (!reponse.trim()) {
      setErreur("Écrivez votre réponse pour l'agent.");
      return;
    }
    setEnCours(true);
    setErreur(null);
    try {
      const r = await api.repondreApprobation(d.id, "repondue", reponse.trim());
      const texte = `Réponse à « ${props.titre} » envoyée${
        r.agent_reveille ? " ; l'agent la lira au prochain tour." : " ; l'agent la lira à sa reprise."
      }`;
      annoncer(texte);
      props.apres?.(texte);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  const Titre = props.niveau === 4 ? "h4" : "h3";
  return (
    <article aria-labelledby={`${ids}-titre`} className="approbation">
      <Titre id={`${ids}-titre`}>{props.titre}</Titre>
      <p className="texte-preserve">{d.raison}</p>
      <p className="petit attenue">
        Question · l'agent continue sans attendre
        {categorie ? ` · engage : ${LIBELLES_ENGAGEMENTS[categorie] ?? categorie}` : ""}
        {d.expiration ? ` · sans réponse le ${dateLisible(d.expiration)}, il choisira l'option prudente` : ""}
      </p>
      {d.consequences ? <p className="petit texte-preserve">Contexte : {d.consequences}</p> : null}
      <ChampTexte
        label="Votre réponse"
        name={`reponse-${d.id}`}
        valeur={reponse}
        onChange={setReponse}
        multiligne
      />
      {erreur ? <MessageErreur message={erreur} /> : null}
      <div className="actions">
        <Button className="bouton" isDisabled={enCours} onPress={() => void envoyer()}>
          Répondre<span className="visuellement-cache"> à « {props.titre} »</span>
        </Button>
      </div>
    </article>
  );
}
