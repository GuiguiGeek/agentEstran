// Configuration : chaque fichier de config/ modifiable par formulaire, avec validation en
// direct et aide contextuelle (EF-GUI-03, ADR 0049) ; puis l'assistant de premier lancement
// (EF-INS-04, ADR 0043) et la reprise de ses étapes passées.

import { useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { api, assistant } from "../api";
import type { DescriptionConfig, EtatAssistant, FichierConfig } from "../api";
import { cleChemin, FormulaireSchema } from "../composants/FormulaireSchema";
import type { Erreur } from "../composants/FormulaireSchema";
import { useDirect } from "../direct";

const LIBELLES: Record<string, string> = { a_faire: "À faire", faite: "Faite", passee: "Passée" };

export function titreConfiguration(chemin: string): string {
  const nom = chemin.split("/")[2] ?? "";
  return nom ? `Configuration : ${TITRES[nom] ?? nom}` : "Configuration";
}

const TITRES: Record<string, string> = {
  agents: "Agents",
  modeles: "Registre de modèles",
  roles: "Rôles et niveaux",
  routage: "Routage",
  budgets: "Budgets",
  politique: "Règles d'approbation",
  outils: "Outils",
  sources: "Sources du RAG",
  estran: "Installation et canaux",
  alertes: "Alertes",
  planification: "Tâches planifiées",
  proactif: "Recherche proactive",
};

export function PageConfiguration({ chemin }: { chemin: string }) {
  const nom = chemin.split("/")[2];
  if (nom) return <EditeurConfiguration nom={nom} />;
  return (
    <>
      <ListeFichiers />
      <Assistant />
    </>
  );
}

function ListeFichiers() {
  const [fichiers, setFichiers] = useState<FichierConfig[] | null>(null);
  const [dossier, setDossier] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  useEffect(() => {
    api
      .configuration()
      .then((r) => {
        setFichiers(r.fichiers);
        setDossier(r.dossier);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);
  return (
    <section aria-labelledby="titre-fichiers-config" className="carte-surface">
      <h2 id="titre-fichiers-config">Fichiers de configuration</h2>
      {erreur ? (
        <p className="message erreur" role="alert">
          {erreur}
        </p>
      ) : null}
      {fichiers === null ? (
        <p>Chargement…</p>
      ) : (
        <>
          <p className="petit attenue">
            Dossier {dossier}. Chaque enregistrement garde la version précédente dans .precedent/ et les commentaires du
            fichier.
          </p>
          <ul className="grille-agents">
            {fichiers.map((f) => (
              <li key={f.nom}>
                <a href={`#/configuration/${f.nom}`}>{f.titre}</a>
                <p className="petit">{f.description}</p>
                <p className="petit attenue">
                  {f.fichier}
                  {f.existe ? "" : " (absent : valeurs par défaut)"}
                  {f.a_chaud ? "" : " · redémarrage nécessaire"}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function EditeurConfiguration({ nom }: { nom: string }) {
  const { annoncer } = useDirect();
  const [description, setDescription] = useState<DescriptionConfig | null>(null);
  const [valeur, setValeur] = useState<Record<string, unknown>>({});
  const [erreurs, setErreurs] = useState<Erreur[]>([]);
  const [modifie, setModifie] = useState(false);
  const [message, setMessage] = useState<{ texte: string; erreur: boolean } | null>(null);
  const [validation, setValidation] = useState<"a-jour" | "en-cours">("a-jour");
  const tour = useRef(0);

  useEffect(() => {
    setDescription(null);
    api
      .lireConfiguration(nom)
      .then((d) => {
        setDescription(d);
        setValeur(d.valeur);
        setErreurs(d.erreurs);
        setModifie(false);
      })
      .catch((e: Error) => setMessage({ texte: e.message, erreur: true }));
  }, [nom]);

  useEffect(() => {
    if (!modifie) return;
    const numero = ++tour.current;
    setValidation("en-cours");
    const minuterie = window.setTimeout(() => {
      api
        .validerConfiguration(nom, valeur)
        .then((r) => {
          if (numero !== tour.current) return;
          setErreurs(r.erreurs);
          setValidation("a-jour");
        })
        .catch((e: Error) => setMessage({ texte: e.message, erreur: true }));
    }, 300);
    return () => window.clearTimeout(minuterie);
  }, [nom, valeur, modifie]);

  if (!description)
    return message ? (
      <p className="message erreur" role="alert">
        {message.texte}
      </p>
    ) : (
      <p>Chargement…</p>
    );

  const enregistrer = async () => {
    try {
      const r = await api.enregistrerConfiguration(nom, valeur);
      setModifie(false);
      const texte = r.redemarrage_requis
        ? `${description.fichier} enregistré. Redémarrez le superviseur pour l'appliquer.`
        : `${description.fichier} enregistré ; le superviseur le relit de lui-même.`;
      setMessage({ texte, erreur: false });
      annoncer(texte);
    } catch (e) {
      setMessage({ texte: (e as Error).message, erreur: true });
    }
  };

  return (
    <>
      <p>
        <a href="#/configuration">Tous les fichiers de configuration</a>
      </p>
      <p>
        {description.description} Fichier : {description.fichier}.
      </p>
      <form
        className="formulaire-config"
        aria-label={`Configuration : ${description.titre}`}
        onSubmit={(e) => {
          e.preventDefault();
          void enregistrer();
        }}
      >
        <FormulaireSchema
          schema={description.schema}
          valeur={valeur}
          aides={description.aides}
          erreurs={erreurs}
          onChange={(v) => {
            setValeur(v);
            setModifie(true);
            setMessage(null);
          }}
        />
        <div className="barre-enregistrement">
          <p role="status" className={erreurs.length ? "texte-erreur" : undefined}>
            {validation === "en-cours"
              ? "Vérification…"
              : erreurs.length
                ? `${erreurs.length} erreur${erreurs.length > 1 ? "s" : ""} à corriger : ${erreurs
                    .map((e) => `${cleChemin(e.chemin) || "fichier"} : ${e.message}`)
                    .join(" ; ")}`
                : modifie
                  ? "Configuration valide, pas encore enregistrée."
                  : "Configuration valide."}
          </p>
          <Button type="submit" className="bouton" isDisabled={!modifie || erreurs.length > 0 || validation === "en-cours"}>
            Enregistrer {description.fichier}
          </Button>
        </div>
        {message ? (
          <p className={`message ${message.erreur ? "erreur" : "succes"}`} role={message.erreur ? "alert" : "status"}>
            {message.texte}
          </p>
        ) : null}
      </form>
    </>
  );
}

function Assistant() {
  const [etat, setEtat] = useState<EtatAssistant | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    assistant
      .etat()
      .then(setEtat)
      .catch((e: Error) => setErreur(e.message));
  }, []);

  if (erreur) return <p className="message erreur">{erreur}</p>;
  if (!etat) return <p>Chargement…</p>;
  if (!etat.disponible) return <p>L'assistant de configuration n'est pas disponible ici.</p>;

  return (
    <section aria-labelledby="titre-assistant" className="carte-surface">
      <h2 id="titre-assistant">Assistant de premier lancement</h2>
      <table className="tableau">
        <caption className="visuellement-cache">Étapes de la configuration et leur état</caption>
        <thead>
          <tr>
            <th scope="col">Étape</th>
            <th scope="col">État</th>
          </tr>
        </thead>
        <tbody>
          {etat.etapes.map((e) => (
            <tr key={e.id}>
              <th scope="row">{e.titre}</th>
              <td>
                <span className={`pastille ${e.statut === "faite" ? "succes" : "attenue"}`}>{LIBELLES[e.statut]}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        {etat.passees.length
          ? `${etat.passees.length} étape(s) passée(s) : vous pouvez les faire maintenant.`
          : "Toutes les étapes sont faites ; l'assistant peut tout de même être rouvert pour changer un réglage."}
      </p>
      <div className="actions">
        <Button
          className="bouton"
          onPress={() => {
            assistant
              .reprendre()
              .then(() => window.dispatchEvent(new Event("estran:session")))
              .catch((e: Error) => setErreur(e.message));
          }}
        >
          Rouvrir l'assistant
        </Button>
      </div>
    </section>
  );
}
