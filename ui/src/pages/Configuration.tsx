// Configuration : chaque fichier de config/ modifiable par formulaire, avec validation en
// direct et aide contextuelle (EF-GUI-03, ADR 0049) ; puis l'assistant de premier lancement
// (EF-INS-04, ADR 0043) et la reprise de ses étapes passées.

import { useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { api, assistant, dateLisible } from "../api";
import type { DescriptionConfig, EtatAssistant, FichierConfig } from "../api";
import { cleChemin, FormulaireSchema } from "../composants/FormulaireSchema";
import type { Erreur, Listes } from "../composants/FormulaireSchema";
import { useDirect } from "../direct";
import { BoutonSuppression } from "../composants/Confirmation";
import { ChampTexte } from "../composants/Champs";
import { JetonsApi } from "../composants/JetonsApi";
import { ModelesLocauxProposes } from "../composants/ModelesLocaux";
import { useAcces } from "../Portail";
import { clesPossibles, inscrireCle } from "../webauthn";
import { MessageErreur } from "../composants/Erreur";

const LIBELLES: Record<string, string> = { a_faire: "À faire", faite: "Faite", passee: "Passée" };

export function titreConfiguration(chemin: string): string {
  const nom = chemin.split("/")[2] ?? "";
  return nom ? `Configuration : ${TITRES_CONFIGURATION[nom] ?? nom}` : "Configuration";
}

export const TITRES_CONFIGURATION: Record<string, string> = {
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
  if (nom === "modeles") return <RegistreModeles />;
  if (nom) return <EditeurConfiguration nom={nom} />;
  return (
    <>
      <ListeFichiers />
      <ClesAcces />
      <JetonsApi />
      <Assistant />
    </>
  );
}

/** Registre : modèles locaux proposés d'abord ; un ajout recharge le formulaire (ADR 0055). */
function RegistreModeles() {
  const [version, setVersion] = useState(0);
  return (
    <>
      <h2>Modèles locaux</h2>
      <ModelesLocauxProposes apres={() => setVersion((v) => v + 1)} />
      <EditeurConfiguration key={version} nom="modeles" />
    </>
  );
}

function ClesAcces() {
  const { authentification } = useAcces();
  const { annoncer } = useDirect();
  const [cles, setCles] = useState<{ id: string; nom: string; cree_le: string; derniere_utilisation: string | null }[] | null>(
    null,
  );
  const [nom, setNom] = useState("");
  const [message, setMessage] = useState<{ texte: string; erreur: boolean } | null>(null);
  const [enCours, setEnCours] = useState(false);
  const { possible, conseil } = clesPossibles();

  const lire = () => {
    api
      .clesAcces()
      .then((r) => setCles(r.cles))
      .catch((e: Error) => setMessage({ texte: e.message, erreur: true }));
  };
  useEffect(lire, []);

  if (!authentification) return null;
  return (
    <section aria-labelledby="titre-cles" className="carte-surface">
      <h2 id="titre-cles">Clés d'accès</h2>
      <p className="petit attenue">
        Une clé de sécurité, l'empreinte ou le visage de cet appareil, ou un téléphone, à la place du mot de passe. Seule
        la clé publique est gardée, dans acces.json.
      </p>
      {cles === null ? (
        <p>Chargement…</p>
      ) : cles.length === 0 ? (
        <p>Aucune clé inscrite.</p>
      ) : (
        <ul className="liste-propositions" aria-label="Clés inscrites">
          {cles.map((c) => (
            <li key={c.id}>
              <strong>{c.nom}</strong>
              <span className="petit attenue">
                {" "}
                · inscrite le {dateLisible(c.cree_le)} · dernière connexion {dateLisible(c.derniere_utilisation)}
              </span>{" "}
              <BoutonSuppression
                petit
                libelle="Retirer"
                cible={`la clé « ${c.nom} »`}
                consequence="Elle ne pourra plus ouvrir de session ; le mot de passe et les autres clés restent valables."
                onConfirmer={async () => {
                  await api.retirerCle(c.id);
                  annoncer(`Clé « ${c.nom} » retirée.`);
                  lire();
                }}
              />
            </li>
          ))}
        </ul>
      )}
      {possible ? (
        <form
          className="barre-outils"
          onSubmit={(e) => {
            e.preventDefault();
            setEnCours(true);
            inscrireCle(nom.trim())
              .then(() => {
                const texte = `Clé « ${nom.trim() || "Clé d'accès"} » inscrite.`;
                setMessage({ texte, erreur: false });
                annoncer(texte);
                setNom("");
                lire();
              })
              .catch((err: Error) =>
                setMessage({ texte: err.name === "NotAllowedError" ? "Inscription annulée ou refusée." : err.message, erreur: true }),
              )
              .finally(() => setEnCours(false));
          }}
        >
          <ChampTexte label="Nom de la clé" valeur={nom} onChange={setNom} aide="Pour la reconnaître : « Clé USB », « Téléphone »…" />
          <Button type="submit" className="bouton" isDisabled={enCours}>
            Inscrire une clé d'accès
          </Button>
        </form>
      ) : (
        <p className="petit attenue">{conseil}</p>
      )}
      {message ? (
        <p className={`message ${message.erreur ? "erreur" : "succes"}`} role={message.erreur ? "alert" : "status"}>
          {message.texte}
        </p>
      ) : null}
    </section>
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
        <MessageErreur message={erreur} />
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

/** Agents, projets, modèles et niveaux de l'installation, proposés dans les formulaires. */
function useListes(): Listes {
  const { etat } = useDirect();
  const agents = (etat?.agents ?? []).map((a) => a.nom);
  const cleAgents = agents.join(",");
  const [autres, setAutres] = useState<Listes>({});
  useEffect(() => {
    let actif = true;
    const nomsAgents = cleAgents ? cleAgents.split(",") : [];
    void Promise.all([
      api.lireConfiguration("modeles").catch(() => null),
      api.lireConfiguration("roles").catch(() => null),
      Promise.all(nomsAgents.map((a) => api.kanban(a).then((k) => k.projets).catch(() => [] as string[]))),
    ]).then(([modeles, roles, projets]) => {
      if (!actif) return;
      const listeModeles = (modeles?.valeur as { modeles?: { nom?: string }[] } | undefined)?.modeles ?? [];
      const niveaux = (roles?.valeur as { niveaux?: Record<string, unknown> } | undefined)?.niveaux ?? {};
      setAutres({
        modeles: listeModeles.map((m) => m.nom ?? "").filter(Boolean),
        niveaux: Object.keys(niveaux),
        projets: [...new Set(projets.flat())].sort(),
      });
    });
    return () => {
      actif = false;
    };
  }, [cleAgents]);
  return { ...autres, agents };
}

function EditeurConfiguration({ nom }: { nom: string }) {
  const { annoncer } = useDirect();
  const listes = useListes();
  const [description, setDescription] = useState<DescriptionConfig | null>(null);
  const [valeur, setValeur] = useState<Record<string, unknown>>({});
  // Valeur au chargement ou au dernier enregistrement : fixe la place de chaque réglage.
  const [initial, setInitial] = useState<Record<string, unknown>>({});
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
        setInitial(d.valeur);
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
        .catch((e: Error) => {
          if (numero !== tour.current) return;
          setValidation("a-jour");
          setMessage({ texte: e.message, erreur: true });
        });
    }, 300);
    return () => window.clearTimeout(minuterie);
  }, [nom, valeur, modifie]);

  if (!description)
    return message ? (
      <MessageErreur message={message.texte} />
    ) : (
      <p>Chargement…</p>
    );

  const enregistrer = async () => {
    try {
      const r = await api.enregistrerConfiguration(nom, valeur);
      setInitial(valeur);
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
        {description.description} <span className="petit attenue">Fichier {description.fichier}.</span>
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
          initial={initial}
          nom={nom}
          listes={listes}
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

  if (erreur) return <MessageErreur message={erreur} />;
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
