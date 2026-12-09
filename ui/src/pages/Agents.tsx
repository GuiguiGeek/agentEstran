// État du superviseur et des agents, avec suspension, reprise et message au propriétaire.

import { useState } from "react";
import { Button, Form } from "react-aria-components";
import { api, dateLisible, LIBELLES_ETATS_AGENT } from "../api";
import type { EtatAgent } from "../api";
import { ChampTexte } from "../composants/Champs";
import { useDirect } from "../direct";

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

export function PageAgents() {
  const { etat, erreurEtat } = useDirect();

  if (erreurEtat) return <p className="message erreur">{erreurEtat}</p>;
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
        {sup.config?.erreur ? (
          <p className="message erreur">Configuration refusée : {sup.config.erreur}</p>
        ) : null}
        {sup.config?.redemarrage_requis ? (
          <p className="message alerte">
            estran.yaml a changé : redémarrez le superviseur pour l'appliquer.
          </p>
        ) : null}
        {!etat.commandes_disponibles ? (
          <p className="message info">
            Cette interface tourne hors du superviseur : l'état est en lecture seule et les
            commandes aux agents sont indisponibles. Lancez « estran superviseur » pour les activer.
          </p>
        ) : null}
      </section>

      <h2>Agents</h2>
      {etat.agents.length === 0 ? (
        <p>
          Aucun agent. Créez-en un avec « estran donnees initialiser --agent principal ».
        </p>
      ) : (
        <ul className="grille-agents" aria-label="Agents">
          {etat.agents.map((agent) => (
            <li key={agent.nom}>
              <FicheAgent agent={agent} commandes={etat.commandes_disponibles} />
            </li>
          ))}
        </ul>
      )}
    </>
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
