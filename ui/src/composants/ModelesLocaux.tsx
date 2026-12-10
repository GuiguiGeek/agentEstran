// Modèles locaux proposés selon la machine détectée (ADR 0055) : le conseillé, le plus petit
// (qui tourne même sur un processeur modeste), téléchargement par Ollama et ajout au registre.
// Servi dans l'assistant (étape « Modèles de langage ») et dans Configuration > Registre.

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { assistant } from "../api";
import type { ModeleLocalPropose, ModelesLocaux, Verification } from "../api";
import { ResultatVerification } from "../assistant/communs";
import { ChampTexte } from "./Champs";

/** Relecture de l'avancement, seulement tant qu'un téléchargement est en cours. */
const INTERVALLE_SUIVI_MS = 2000;

const MATERIEL: Record<ModeleLocalPropose["materiel"], string> = {
  gpu: "carte graphique",
  unifiee: "puce Apple",
  cpu: "processeur",
};

function nombre(valeur: number): string {
  return valeur.toLocaleString("fr-FR", { maximumFractionDigits: 1 });
}

function CarteModele({
  m,
  ollama,
  pointAcces,
  rafraichir,
}: {
  m: ModeleLocalPropose;
  ollama: boolean;
  pointAcces: string;
  rafraichir: () => void;
}) {
  const [resultat, setResultat] = useState<Verification | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const titre = `modele-local-${m.nom_registre}`;
  const enCours = m.telechargement?.etat === "en_cours";

  async function ajouter() {
    setEnvoi(true);
    setResultat(null);
    try {
      setResultat(await assistant.ajouterModeleLocal(m.identifiant, pointAcces));
      rafraichir();
    } catch (exc) {
      setResultat({ ok: false, message: (exc as Error).message, aide: [], details: {} });
    } finally {
      setEnvoi(false);
    }
  }

  async function telecharger() {
    setEnvoi(true);
    setResultat(null);
    try {
      await assistant.telechargerModeleLocal(m.identifiant, pointAcces);
      rafraichir();
    } catch (exc) {
      setResultat({ ok: false, message: (exc as Error).message, aide: [], details: {} });
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <li className="carte-surface fournisseur" aria-labelledby={titre}>
      <h4 id={titre}>
        {m.libelle}
        {m.conseille ? <span className="pastille succes petit">Conseillé</span> : null}
        {m.plus_petit ? <span className="pastille info petit">Le plus léger</span> : null}
        {m.utilisable ? (
          <span className="pastille succes petit">Utilisable</span>
        ) : m.installe ? (
          <span className="pastille info petit">Installé dans Ollama</span>
        ) : null}
      </h4>
      <p className="petit">{m.usage}</p>
      <dl className="details petit">
        <dt>Téléchargement</dt>
        <dd>{nombre(m.taille_go)} Go</dd>
        <dt>Mémoire en marche</dt>
        <dd>{nombre(m.memoire_go)} Go</dd>
        <dt>Vitesse estimée</dt>
        <dd>
          {m.vitesse_libelle}, environ {nombre(m.vitesse_tps)} tokens par seconde sur le {MATERIEL[m.materiel]}
        </dd>
        <dt>Licence</dt>
        <dd>{m.licence}</dd>
      </dl>
      <p className={`petit ${m.tient ? "" : "texte-erreur"}`}>{m.raison}</p>
      {m.telechargement ? (
        <div role="status" className="petit">
          {m.telechargement.etat === "en_cours" ? (
            <>
              <label htmlFor={`${titre}-progression`}>
                Téléchargement par Ollama : {m.telechargement.statut}
              </label>{" "}
              <progress
                id={`${titre}-progression`}
                max={100}
                value={m.telechargement.pourcent ?? undefined}
              >
                {m.telechargement.pourcent ?? 0} %
              </progress>{" "}
              {m.telechargement.pourcent !== null ? `${m.telechargement.pourcent} %` : null}
            </>
          ) : (
            <p className={`message ${m.telechargement.etat === "fini" ? "succes" : "erreur"}`}>
              {m.telechargement.message}
            </p>
          )}
        </div>
      ) : null}
      {m.utilisable ? null : (
        <div className="actions">
          {m.installe ? (
            <Button className="bouton secondaire" onPress={() => void ajouter()} isDisabled={envoi}>
              {envoi ? "Vérification…" : "Ajouter au registre"}
            </Button>
          ) : ollama ? (
            <Button className="bouton secondaire" onPress={() => void telecharger()} isDisabled={envoi || enCours}>
              {enCours ? "Téléchargement en cours…" : `Télécharger (${nombre(m.taille_go)} Go) et ajouter`}
            </Button>
          ) : (
            <p className="petit">
              Une fois Ollama installé : <code>{m.commande}</code>
            </p>
          )}
        </div>
      )}
      <ResultatVerification resultat={resultat} />
    </li>
  );
}

export function ModelesLocauxProposes({ apres }: { apres?: () => void }) {
  const [donnees, setDonnees] = useState<ModelesLocaux | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [pointAcces, setPointAcces] = useState("");
  const [recherche, setRecherche] = useState(false);

  const charger = useCallback(() => {
    setRecherche(true);
    return assistant
      .modelesLocaux()
      .then((d) => {
        setDonnees(d);
        setErreur(null);
        setPointAcces((actuel) => actuel || d.point_acces);
      })
      .catch((e: Error) => setErreur(e.message))
      .finally(() => setRecherche(false));
  }, []);

  useEffect(() => {
    void charger();
  }, [charger]);

  const enCours = donnees?.modeles.some((m) => m.telechargement?.etat === "en_cours") ?? false;
  const utilisables = donnees?.modeles.filter((m) => m.utilisable).length ?? 0;
  useEffect(() => {
    if (!enCours) return;
    const minuterie = window.setTimeout(() => void charger(), INTERVALLE_SUIVI_MS);
    return () => window.clearTimeout(minuterie);
  }, [enCours, donnees, charger]);
  // Prévient le parent (liste des modèles utilisables, formulaire du registre) quand un
  // modèle devient utilisable ; pas au premier chargement.
  const rappel = useRef(apres);
  rappel.current = apres;
  const precedent = useRef<number | null>(null);
  useEffect(() => {
    if (!donnees) return;
    if (precedent.current !== null && utilisables > precedent.current) rappel.current?.();
    precedent.current = utilisables;
  }, [donnees, utilisables]);

  if (!donnees)
    return erreur ? (
      <p className="message erreur" role="alert">
        Impossible d'évaluer les modèles locaux : {erreur}
      </p>
    ) : (
      <p>Évaluation des modèles locaux pour cette machine…</p>
    );

  const ollama = donnees.serveurs.find((s) => s.nom === "Ollama");
  const proposes = donnees.modeles.filter((m) => (m.tient && m.vitesse !== "trop_lente") || m.plus_petit);
  const ecartes = donnees.modeles.filter((m) => !proposes.includes(m));
  return (
    <section aria-labelledby="titre-modeles-locaux" className="carte-surface">
      <h3 id="titre-modeles-locaux">Modèles locaux proposés pour cette machine</h3>
      <p className="petit">
        Gratuits et privés : ils tournent ici, sans clé ni connexion. Estimation pour {nombre(donnees.machine.ram_go)}{" "}
        Go de mémoire vive (environ {nombre(donnees.machine.memoire_disponible_go)} Go laissés à un modèle)
        {donnees.machine.gpus.length ? ` et ${donnees.machine.gpus.join(", ")}` : ", sans carte graphique"}.
      </p>
      <div role="status" className="petit">
        {ollama ? (
          <p className="message succes">
            Ollama répond à {ollama.point_acces} ({ollama.modeles.length} modèle(s) installé(s)).
          </p>
        ) : (
          <p className="message alerte">Ollama n'a pas été trouvé sur cette machine.</p>
        )}
      </div>
      {ollama ? null : (
        <>
          <p className="petit">Pour faire tourner un modèle ici, installez Ollama (gratuit) :</p>
          <ol className="marche-a-suivre petit">
            {donnees.installation.etapes.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ol>
          <p className="petit">
            <a href={donnees.installation.lien} target="_blank" rel="noreferrer">
              Télécharger Ollama<span className="visuellement-cache"> (nouvel onglet)</span>
            </a>
          </p>
        </>
      )}
      <ChampTexte
        label="Adresse d'Ollama"
        valeur={pointAcces}
        onChange={setPointAcces}
        aide="Sur cette machine : http://127.0.0.1:11434/v1 ; sur une autre : http://adresse:11434/v1"
      />
      <div className="actions">
        <Button className="bouton secondaire" onPress={() => void charger()} isDisabled={recherche}>
          {recherche ? "Recherche…" : "Chercher à nouveau"}
        </Button>
      </div>
      <ul className="liste-modeles-locaux">
        {proposes.map((m) => (
          <CarteModele
            key={m.identifiant}
            m={m}
            ollama={Boolean(ollama)}
            pointAcces={pointAcces}
            rafraichir={() => void charger()}
          />
        ))}
      </ul>
      {ecartes.length ? (
        <details className="petit">
          <summary>Trop lourds ou trop lents pour cette machine ({ecartes.length})</summary>
          <ul>
            {ecartes.map((m) => (
              <li key={m.identifiant}>
                {m.libelle} : {m.raison}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
