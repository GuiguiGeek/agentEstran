// Accueil et page Agents. Sur l'accueil, les actions fréquentes tiennent en deux clics au plus
// (EF-GUI-04) : demander, approuver ou refuser, créer une tâche, suspendre un agent.

import { useCallback, useEffect, useState } from "react";
import { Button, Form } from "react-aria-components";
import { api, dateLisible, LIBELLES_ETATS_AGENT, montant } from "../api";
import type { DemandeApprobation, EtatAgent } from "../api";
import { ChampTexte } from "../composants/Champs";
import { BoutonSuppression } from "../composants/Confirmation";
import { useDirect } from "../direct";
import { NouvelleCarte } from "../composants/NouvelleCarte";
import { ZoneDemande } from "../composants/Demande";
import { MessageErreur } from "../composants/Erreur";
import { useFrequence } from "../frequences";

const CLASSES_ETAT: Record<string, string> = {
  actif: "succes",
  inactif: "info",
  demarrage: "info",
  suspendu: "alerte",
  redemarrage: "erreur",
  arret: "alerte",
  arrete: "attenue",
  inconnu: "attenue",
};

/** Accueil (ADR 0064) : la demande, ce qui attend une réponse, puis les agents et leurs actions. */
export function PageAccueil() {
  const { etat, erreurEtat } = useDirect();
  return (
    <>
      <section aria-labelledby="titre-demande" className="carte-surface">
        <h2 id="titre-demande">Nouvelle demande</h2>
        <ZoneDemande titre="Nouvelle demande" />
      </section>
      <EnAttente />
      {erreurEtat ? (
        <MessageErreur message={erreurEtat} />
      ) : !etat ? (
        <p>Chargement de l'état…</p>
      ) : (
        <>
          <AvertissementsSuperviseur />
          <h2>Vos agents</h2>
          <ListeAgents />
        </>
      )}
    </>
  );
}

/** Agents : superviseur et fiche de chaque agent. */
export function PageAgents() {
  const { etat, erreurEtat } = useDirect();

  if (erreurEtat) return <MessageErreur message={erreurEtat} />;
  if (!etat) return <p>Chargement de l'état…</p>;

  const sup = etat.superviseur;
  return (
    <>
      <section aria-labelledby="titre-superviseur" className="carte-surface">
        <h2 id="titre-superviseur">Superviseur</h2>
        <dl className="details">
          <div>
            <dt>État</dt>
            <dd>
              <span className={`pastille ${sup.en_marche ? "succes" : "attenue"}`}>
                {sup.en_marche ? "En marche" : "Arrêté"}
              </span>
            </dd>
          </div>
          {sup.pid ? (
            <div>
              <dt>Processus</dt>
              <dd>{sup.pid}</dd>
            </div>
          ) : null}
          <div>
            <dt>Démarré le</dt>
            <dd>{dateLisible(sup.demarre_le)}</dd>
          </div>
          <div>
            <dt>Version d'Estran</dt>
            <dd>{etat.version}</dd>
          </div>
        </dl>
        <AvertissementsSuperviseur />
      </section>

      <h2>Agents</h2>
      <ListeAgents />
    </>
  );
}

function AvertissementsSuperviseur() {
  const { etat } = useDirect();
  if (!etat) return null;
  const sup = etat.superviseur;
  return (
    <>
      {sup.config?.erreur ? <p className="message erreur">Configuration refusée : {sup.config.erreur}</p> : null}
      {sup.config?.redemarrage_requis ? (
        <p className="message alerte">estran.yaml a changé : redémarrez le superviseur pour l'appliquer.</p>
      ) : null}
      {!etat.commandes_disponibles ? (
        <p className="message info">
          Cette interface tourne hors du superviseur : l'état est en lecture seule et les commandes aux agents sont
          indisponibles. Lancez « estran superviseur » pour les activer.
        </p>
      ) : null}
    </>
  );
}

function ListeAgents() {
  const { etat } = useDirect();
  if (!etat) return null;
  return etat.agents.length === 0 ? (
    <p>Aucun agent. Créez-en un avec « estran donnees initialiser --agent principal ».</p>
  ) : (
    <ul className="grille-agents" aria-label="Agents">
      {etat.agents.map((agent) => (
        <li key={agent.nom}>
          <FicheAgent agent={agent} commandes={etat.commandes_disponibles} />
        </li>
      ))}
    </ul>
  );
}

function FicheAgent({ agent, commandes }: { agent: EtatAgent; commandes: boolean }) {
  const { annoncer } = useDirect();
  const [message, setMessage] = useState("");
  const [retour, setRetour] = useState<{ texte: string; erreur: boolean } | null>(null);
  const titre = `agent-${agent.nom}`;
  const vivant = !["arrete", "inconnu", "redemarrage"].includes(agent.etat);

  async function agir(action: "suspendre" | "reprendre" | "message") {
    try {
      await api.commander(agent.nom, action, action === "message" ? message : undefined);
      const texte =
        action === "message"
          ? "Message transmis à l'agent."
          : action === "suspendre"
            ? "Suspension demandée."
            : "Reprise demandée.";
      setRetour({ texte, erreur: false });
      annoncer(`${agent.nom} : ${texte}`);
      if (action === "message") setMessage("");
    } catch (e) {
      setRetour({ texte: (e as Error).message, erreur: true });
    }
  }

  return (
    <article className="carte-surface" aria-labelledby={titre}>
      <h3 id={titre}>{agent.nom}</h3>
      <p>
        <span className={`pastille ${CLASSES_ETAT[agent.etat] ?? "attenue"}`}>
          {LIBELLES_ETATS_AGENT[agent.etat] ?? agent.etat}
        </span>
      </p>
      <dl className="details">
        <div>
          <dt>Dernier signe de vie</dt>
          <dd>{dateLisible(agent.dernier_battement)}</dd>
        </div>
        <div>
          <dt>Redémarrages</dt>
          <dd>{agent.redemarrages ?? 0}</dd>
        </div>
        {agent.motif_suspension ? (
          <div>
            <dt>Motif de suspension</dt>
            <dd>{agent.motif_suspension}</dd>
          </div>
        ) : null}
        {agent.derniere_erreur ? (
          <div>
            <dt>Dernière erreur</dt>
            <dd className="texte-erreur">{agent.derniere_erreur}</dd>
          </div>
        ) : null}
      </dl>
      <div className="actions">
        <NouvelleCarte
          agent={agent.nom}
          projets={[]}
          libelle={`Nouvelle tâche pour ${agent.nom}`}
          apres={(carte) => {
            const texte = `Tâche « ${carte.titre} » créée.`;
            setRetour({ texte, erreur: false });
            annoncer(`${agent.nom} : ${texte}`);
          }}
        />
      </div>
      {commandes ? (
        <>
          <div className="actions">
            {agent.etat === "suspendu" ? (
              <Button className="bouton" onPress={() => agir("reprendre")} isDisabled={!vivant}>
                Reprendre {agent.nom}
              </Button>
            ) : (
              <Button
                className="bouton secondaire"
                onPress={() => agir("suspendre")}
                isDisabled={!vivant}
              >
                Suspendre {agent.nom}
              </Button>
            )}
            <BoutonSuppression
              libelle="Supprimer"
              cible={`l'agent « ${agent.nom} »`}
              consequence={`Son dossier (kanban, mémoire, index) part dans la corbeille de la racine des données ; son profil est retiré. Un agent doit être suspendu avant d'être supprimé.`}
              onConfirmer={async () => {
                await api.supprimerAgent(agent.nom);
                annoncer(`Agent ${agent.nom} supprimé.`);
              }}
            />
          </div>
          <Form
            className="formulaire-message"
            onSubmit={(e) => {
              e.preventDefault();
              void agir("message");
            }}
          >
            <ChampTexte
              label={`Message pour ${agent.nom}`}
              valeur={message}
              onChange={setMessage}
              aide="Lu par l'agent à son prochain appel de modèle."
              requis
              multiligne
            />
            <Button type="submit" className="bouton" isDisabled={!vivant}>
              Envoyer le message
            </Button>
          </Form>
        </>
      ) : null}
      {retour ? (
        <p className={`message ${retour.erreur ? "erreur" : "succes"}`} role="status">
          {retour.texte}
        </p>
      ) : null}
    </article>
  );
}

const LIBELLES_CATEGORIES: Record<string, string> = {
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

function EnAttente() {
  const { annoncer } = useDirect();
  const [demandes, setDemandes] = useState<DemandeApprobation[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [retour, setRetour] = useState<string | null>(null);
  const [commentaires, setCommentaires] = useState<Record<string, string>>({});

  const [propositions, setPropositions] = useState(0);

  const lire = useCallback(() => {
    api
      .approbations()
      .then((r) => {
        setDemandes(r.demandes);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
    api
      .propositions()
      .then((r) => setPropositions(r.propositions.length))
      .catch(() => setPropositions(0));
  }, []);

  const periode = useFrequence("agents_s");
  useEffect(() => {
    lire();
    const minuterie = window.setInterval(lire, periode);
    return () => window.clearInterval(minuterie);
  }, [lire, periode]);

  async function repondre(d: DemandeApprobation, reponse: "approuvee" | "refusee") {
    // Le commentaire n'accompagne que le refus : il est remis au modèle avec le refus (ADR 0076).
    const commentaire = reponse === "refusee" ? (commentaires[d.id] ?? "").trim() : "";
    try {
      const r = await api.repondreApprobation(d.id, reponse, commentaire);
      setCommentaires(({ [d.id]: _retire, ...reste }) => reste);
      const texte = `Demande « ${d.titre_carte || d.carte} » ${reponse === "approuvee" ? "approuvée" : "refusée"}${
        r.agent_reveille ? " ; l'agent reprend la carte." : "."
      }`;
      setRetour(texte);
      annoncer(texte);
    } catch (e) {
      setErreur((e as Error).message);
    }
    lire();
  }

  const total = (demandes?.length ?? 0) + propositions;
  return (
    <section aria-labelledby="titre-approbations" className="carte-surface">
      <h2 id="titre-approbations">En attente de vous{total ? ` (${total})` : ""}</h2>
      {propositions ? (
        <p>
          <a href="#/propositions">
            {propositions === 1 ? "1 proposition" : `${propositions} propositions`} de la recherche proactive à examiner
          </a>
        </p>
      ) : null}
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {demandes === null ? (
        <p>Chargement…</p>
      ) : demandes.length === 0 ? (
        <p>Aucune demande d'approbation en attente.</p>
      ) : (
        <ul className="liste-propositions" aria-label="Demandes d'approbation">
          {demandes.map((d) => (
            <li key={d.id}>
              <article aria-labelledby={`demande-${d.id}`}>
                <h3 id={`demande-${d.id}`}>
                  {d.agent} : {d.titre_carte || d.carte}
                </h3>
                <p>{d.raison || "Aucune raison donnée."}</p>
                <p className="petit attenue">
                  {d.outil ? `Outil ${d.outil}` : d.nature}
                  {d.categories.length ? ` · ${d.categories.map((c) => LIBELLES_CATEGORIES[c] ?? c).join(", ")}` : ""}
                  {d.cout_estime !== null ? ` · coût estimé ${montant(d.cout_estime)} $` : ""}
                  {d.expiration ? ` · expire le ${dateLisible(d.expiration)}` : ""}
                </p>
                {d.consequences ? <p className="petit">Conséquences : {d.consequences}</p> : null}
                <ChampTexte
                  label="Consigne pour l'agent en cas de refus (facultatif)"
                  name={`commentaire-${d.id}`}
                  valeur={commentaires[d.id] ?? ""}
                  onChange={(v) => setCommentaires((c) => ({ ...c, [d.id]: v }))}
                  aide="Transmise au modèle avec le refus, par exemple : « rappelle ecrire_fichier avec mode ajouter »."
                  multiligne
                />
                <div className="actions">
                  <Button className="bouton" onPress={() => void repondre(d, "approuvee")}>
                    Approuver<span className="visuellement-cache"> « {d.titre_carte || d.carte} »</span>
                  </Button>
                  <Button className="bouton secondaire" onPress={() => void repondre(d, "refusee")}>
                    Refuser<span className="visuellement-cache"> « {d.titre_carte || d.carte} »</span>
                  </Button>
                </div>
              </article>
            </li>
          ))}
        </ul>
      )}
      {retour ? (
        <p className="message succes" role="status">
          {retour}
        </p>
      ) : null}
    </section>
  );
}
