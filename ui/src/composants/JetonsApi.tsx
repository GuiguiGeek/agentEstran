// Jetons d'API (ADR 0096) : un programme du propriétaire (script, domotique, autre machine)
// crée des cartes pour un agent et en suit le résultat. Le jeton n'est montré qu'une fois ; le
// retirer le révoque tout de suite.

import { useEffect, useId, useState } from "react";
import { Button, Form } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { JetonApi } from "../api";
import { useDirect } from "../direct";
import { BoutonSuppression } from "./Confirmation";
import { ChampTexte, Liste } from "./Champs";

export function JetonsApi() {
  const { etat, annoncer } = useDirect();
  const agents = (etat?.agents ?? []).map((a) => a.nom);
  const [jetons, setJetons] = useState<JetonApi[] | null>(null);
  const [nom, setNom] = useState("");
  const [agent, setAgent] = useState("");
  const [projet, setProjet] = useState("api");
  const [nouveau, setNouveau] = useState<{ nom: string; valeur: string } | null>(null);
  const [message, setMessage] = useState<{ texte: string; erreur: boolean } | null>(null);
  const [enCours, setEnCours] = useState(false);
  const idTitre = useId();
  const idNouveau = useId();
  const agentChoisi = agent || agents[0] || "";

  const lire = () => {
    api
      .jetonsApi()
      .then((r) => setJetons(r.jetons))
      .catch((e: Error) => setMessage({ texte: e.message, erreur: true }));
  };
  useEffect(lire, []);

  return (
    <section aria-labelledby={idTitre} className="carte-surface">
      <h2 id={idTitre}>Jetons d'API</h2>
      <p className="petit attenue">
        Un programme muni d'un de ces jetons (script, domotique, autre machine) peut créer des cartes pour un agent, en
        suivre l'état et lire le résultat, à l'adresse de l'interface (routes /api/client). Chaque carte suit le chemin
        habituel : budgets, règles d'approbation, et les décisions restent les vôtres. Seule l'empreinte du jeton est
        gardée.
      </p>
      {jetons === null ? (
        <p>Chargement…</p>
      ) : jetons.length === 0 ? (
        <p>Aucun jeton.</p>
      ) : (
        <ul className="liste-propositions" aria-label="Jetons d'API">
          {jetons.map((j) => (
            <li key={j.id}>
              <strong>{j.nom}</strong>
              <span className="petit attenue">
                {" "}
                · {j.debut}… · agent {j.agent}, projet {j.projet} · créé le {dateLisible(j.cree_le)} · dernier usage {dateLisible(j.derniere_utilisation)}
              </span>{" "}
              <BoutonSuppression
                petit
                libelle="Retirer"
                cible={`le jeton « ${j.nom} »`}
                consequence="Le programme ne pourra plus créer ni suivre de carte ; les cartes déjà créées restent."
                onConfirmer={async () => {
                  await api.retirerJetonApi(j.id);
                  annoncer(`Jeton « ${j.nom} » retiré.`);
                  lire();
                }}
              />
            </li>
          ))}
        </ul>
      )}
      {nouveau ? (
        <div className="carte-surface" role="region" aria-labelledby={idNouveau}>
          <h3 id={idNouveau}>Jeton « {nouveau.nom} »</h3>
          <p>Copiez-le maintenant dans le client : il ne sera plus jamais affiché.</p>
          <p>
            <code className="phrase">{nouveau.valeur}</code>
          </p>
          <div className="barre-outils">
            <Button
              className="bouton secondaire"
              onPress={() => {
                void navigator.clipboard?.writeText(nouveau.valeur);
                annoncer("Jeton copié.");
              }}
            >
              Copier
            </Button>
            <Button className="bouton secondaire" onPress={() => setNouveau(null)}>
              Masquer
            </Button>
          </div>
        </div>
      ) : null}
      {agents.length === 0 ? (
        <p className="petit attenue">Créez d'abord un agent pour lui confier des tâches.</p>
      ) : (
        <Form
          className="formulaire-tache"
          onSubmit={(e) => {
            e.preventDefault();
            setEnCours(true);
            setMessage(null);
            api
              .creerJetonApi({ nom: nom.trim(), agent: agentChoisi, projet: projet.trim() || "api" })
              .then((r) => {
                setNouveau({ nom: r.jeton.nom, valeur: r.valeur });
                annoncer(`Jeton « ${r.jeton.nom} » créé. Copiez-le maintenant.`);
                setNom("");
                lire();
              })
              .catch((err: Error) => setMessage({ texte: err.message, erreur: true }))
              .finally(() => setEnCours(false));
          }}
        >
          <ChampTexte label="Nom du programme" valeur={nom} onChange={setNom} requis aide="Pour le reconnaître : « Domotique », « Script de sauvegarde »…" />
          <Liste
            label="Agent qui reçoit les tâches"
            options={agents.map((a) => ({ id: a, libelle: a }))}
            valeur={agentChoisi}
            onChange={setAgent}
          />
          <ChampTexte label="Projet des cartes" valeur={projet} onChange={setProjet} aide="Les cartes créées par ce programme y sont rangées." />
          <div className="barre-outils">
            <Button type="submit" className="bouton" isDisabled={enCours}>
              Créer un jeton
            </Button>
          </div>
        </Form>
      )}
      {message ? (
        <p className={`message ${message.erreur ? "erreur" : "succes"}`} role={message.erreur ? "alert" : "status"}>
          {message.texte}
        </p>
      ) : null}
    </section>
  );
}
