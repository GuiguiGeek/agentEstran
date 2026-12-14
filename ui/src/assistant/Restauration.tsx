// Restaurer une installation existante depuis l'assistant (EF-MIG-01 à 05, ADR 0042-0043) :
// dépôt GitHub, dossier (disque externe, NAS) ou archive d'export, puis analyse et import.

import { useState } from "react";
import type { FormEvent } from "react";
import { Button, Checkbox, Form } from "react-aria-components";
import { assistant } from "../api";
import type { AnalyseImport, RapportImport } from "../api";
import { ChampTexte } from "../composants/Champs";
import { ActionsEtape, Erreur } from "./communs";

export function Restauration({ annuler, fini }: { annuler: () => void; fini: () => void }) {
  const [source, setSource] = useState("");
  const [jeton, setJeton] = useState("");
  const [phrase, setPhrase] = useState("");
  const [phraseRequise, setPhraseRequise] = useState(false);
  const [analyse, setAnalyse] = useState<AnalyseImport | null>(null);
  const [chemins, setChemins] = useState<Record<string, string>>({});
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [reprendre, setReprendre] = useState(false);
  const [rapport, setRapport] = useState<RapportImport | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const github = source.trim().startsWith("https://");

  async function recuperer(e: FormEvent) {
    e.preventDefault();
    setEnvoi(true);
    setErreur(null);
    try {
      const r = await assistant.recuperer(source, jeton, phrase);
      if (r.phrase_requise) {
        setPhraseRequise(true);
        setErreur("Ce dépôt est chiffré : saisissez la phrase de récupération affichée sur l'ancienne machine.");
      } else if (r.analyse) {
        setAnalyse(r.analyse);
        setChemins(Object.fromEntries(r.analyse.chemins.map((c) => [c.ancien, c.proposition ?? ""])));
      }
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  async function importer(e: FormEvent) {
    e.preventDefault();
    setEnvoi(true);
    setErreur(null);
    try {
      const reassociations = Object.fromEntries(Object.entries(chemins).filter(([, n]) => n.trim()));
      const valeurs = Object.fromEntries(Object.entries(secrets).filter(([, v]) => v.trim()));
      setRapport(await assistant.importer(reassociations, valeurs, reprendre));
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  if (rapport) {
    return (
      <div>
        <p className="message succes" role="status">
          Installation restaurée : {rapport.agents.length} agent(s) ({rapport.agents.join(", ") || "aucun"}).
        </p>
        {rapport.secrets_enregistres.length ? (
          <p>Secrets enregistrés dans le coffre : {rapport.secrets_enregistres.join(", ")}.</p>
        ) : null}
        {rapport.remarques.length || rapport.actions_a_verifier.length ? (
          <ul>
            {rapport.remarques.map((r, i) => (
              <li key={`remarque-${i}`}>{r}</li>
            ))}
            {rapport.actions_a_verifier.map((a) => (
              <li key={a.id}>
                Action externe à vérifier : {a.agent} : {a.outil} ({a.statut})
              </li>
            ))}
          </ul>
        ) : null}
        <p>La mémoire et les documents des agents sont réindexés en arrière-plan.</p>
        <ActionsEtape formulaire={false} libelle="Voir le récapitulatif" onContinuer={fini} />
      </div>
    );
  }

  if (analyse) {
    const manquants = analyse.secrets.filter((s) => !s.present);
    const bloque = !analyse.format_compatible || analyse.verrous_actifs.length > 0;
    return (
      <Form onSubmit={(e) => void importer(e)}>
        <section aria-labelledby="titre-point" className="carte-surface">
          <h2 id="titre-point">Point de sauvegarde trouvé</h2>
          <dl className="details">
            <dt>Point</dt>
            <dd>{analyse.point}</dd>
            <dt>Créé le</dt>
            <dd>{new Date(analyse.cree_le).toLocaleString("fr-FR")}</dd>
            <dt>Machine d'origine</dt>
            <dd>
              {analyse.machine_origine.nom ?? "?"} ({analyse.machine_origine.systeme ?? "?"})
            </dd>
            <dt>Agents</dt>
            <dd>{analyse.agents.join(", ") || "aucun"}</dd>
            <dt>Version d'Estran</dt>
            <dd>{analyse.version_estran}</dd>
          </dl>
        </section>
        {!analyse.format_compatible ? (
          <p className="message erreur" role="alert">
            Ce dépôt a été écrit par une version plus récente d'Estran : mettez Estran à jour ici avant de restaurer.
          </p>
        ) : null}
        {analyse.verrous_actifs.length ? (
          <p className="message erreur" role="alert">
            Agent(s) encore actif(s) sur l'ancienne machine :{" "}
            {analyse.verrous_actifs.map((v) => `${v.agent} sur ${v.machine?.nom ?? v.machine_nom ?? "?"}`).join(", ")}. Arrêtez Estran là-bas
            et attendez dix minutes, puis recommencez.
          </p>
        ) : null}
        {analyse.chemins.length ? (
          <section aria-labelledby="titre-chemins" className="carte-surface">
            <h2 id="titre-chemins">Dossiers à retrouver sur cette machine</h2>
            <p className="petit">Laisser vide garde l'ancien chemin.</p>
            {analyse.chemins.map((c) => (
              <ChampTexte
                key={c.ancien}
                label={`Nouveau chemin pour ${c.ancien}`}
                valeur={chemins[c.ancien] ?? ""}
                onChange={(v) => setChemins({ ...chemins, [c.ancien]: v })}
                aide={`Utilisé dans : ${c.occurrences.join(", ")}`}
              />
            ))}
          </section>
        ) : null}
        {manquants.length ? (
          <section aria-labelledby="titre-secrets" className="carte-surface">
            <h2 id="titre-secrets">Secrets à saisir</h2>
            <p className="petit">
              Les secrets ne voyagent jamais avec la sauvegarde. Laisser vide : à saisir plus tard.
            </p>
            {manquants.map((s) => (
              <ChampTexte
                key={s.nom}
                label={s.nom}
                valeur={secrets[s.nom] ?? ""}
                onChange={(v) => setSecrets({ ...secrets, [s.nom]: v })}
                aide={`Demandé par : ${s.fichiers.join(", ")}`}
                secret
              />
            ))}
          </section>
        ) : null}
        {analyse.verrous_perimes.length ? (
          <Checkbox className="case" isSelected={reprendre} onChange={setReprendre}>
            <span className="case-boite" aria-hidden="true" />
            <span>
              L'ancienne machine n'exécute plus {analyse.verrous_perimes.map((v) => v.agent).join(", ")} : les
              reprendre ici.
            </span>
          </Checkbox>
        ) : null}
        <Erreur message={erreur} />
        <ActionsEtape
          libelle="Importer"
          enCours={envoi}
          desactive={bloque || (analyse.verrous_perimes.length > 0 && !reprendre)}
        />
      </Form>
    );
  }

  return (
    <Form onSubmit={(e) => void recuperer(e)}>
      <p>
        Indiquez où se trouve la sauvegarde de l'ancienne installation : son dépôt GitHub privé, un dossier (disque
        externe, NAS) ou une archive d'export <code>.zip</code>.
      </p>
      <ChampTexte
        label="Dépôt, dossier ou archive"
        valeur={source}
        onChange={(v) => {
          setSource(v);
          setPhraseRequise(false);
        }}
        requis
        aide="Par exemple https://github.com/moi/etat-estran, /media/disque/etat-estran ou /home/moi/estran-export.zip"
      />
      {github ? (
        <ChampTexte
          label="Jeton d'accès GitHub"
          valeur={jeton}
          onChange={setJeton}
          secret
          aide="Jeton à portée limitée à ce dépôt (lecture du contenu)."
        />
      ) : null}
      <ChampTexte
        label="Phrase de récupération"
        valeur={phrase}
        onChange={setPhrase}
        secret
        requis={phraseRequise}
        aide="Seulement si la sauvegarde est chiffrée ; affichée lors de l'activation de l'envoi sur l'ancienne machine."
      />
      <Erreur message={erreur} />
      {envoi ? (
        <p role="status" className="petit">
          Récupération en cours ; cela peut prendre quelques minutes.
        </p>
      ) : null}
      <div className="actions actions-assistant">
        <Button type="submit" className="bouton" isDisabled={envoi || !source.trim()}>
          {envoi ? "Récupération…" : "Récupérer"}
        </Button>
        <Button className="bouton secondaire" onPress={annuler} isDisabled={envoi}>
          Revenir au choix
        </Button>
      </div>
    </Form>
  );
}
