// Étapes de l'assistant de premier lancement (EF-INS-03 à 06, EF-THM-11, ADR 0043).

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Button, FieldError, Form, Input, Label, Text, TextField } from "react-aria-components";
import { api, assistant } from "../api";
import type { ConfigInterface, FournisseurModeles, InfoMachine, Theme, Verification } from "../api";
import { ChampTexte, Choix, Liste } from "../composants/Champs";
import { ModelesLocauxProposes } from "../composants/ModelesLocaux";
import { ReglagesAdaptation } from "../composants/ReglagesAdaptation";
import { rechargerTheme } from "../theme";
import { ActionsEtape, Erreur, ResultatVerification } from "./communs";
import type { PropsEtape } from "./communs";

// --- Affichage et langue (premier écran, EF-THM-11) ---------------------------------------

export function EtapeAccueil({ suite }: PropsEtape) {
  const [config, setConfig] = useState<ConfigInterface | null>(null);
  const [themes, setThemes] = useState<Theme[]>([]);
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const minuterie = useRef<number | undefined>(undefined);

  useEffect(() => {
    api
      .interface()
      .then((r) => {
        setConfig(r.config);
        setThemes(r.themes);
      })
      .catch((e: Error) => setErreur(e.message));
    return () => window.clearTimeout(minuterie.current);
  }, []);

  // Chaque réglage s'applique aussitôt : la suite de l'assistant se lit déjà avec.
  function modifier(nouvelle: ConfigInterface) {
    setConfig(nouvelle);
    window.clearTimeout(minuterie.current);
    minuterie.current = window.setTimeout(() => {
      api
        .enregistrerInterface(nouvelle)
        .then(() => rechargerTheme())
        .catch((e: Error) => setErreur(e.message));
    }, 300);
  }

  async function continuer(e: FormEvent) {
    e.preventDefault();
    if (!config) return;
    setEnvoi(true);
    try {
      window.clearTimeout(minuterie.current);
      await api.enregistrerInterface(config);
      await assistant.langue("fr");
      rechargerTheme();
      await suite("faite");
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <Form onSubmit={(e) => void continuer(e)}>
      <p>
        Bienvenue. Quelques étapes courtes configurent Estran ; chacune peut être passée et reprise
        plus tard depuis la page « Configuration ». Une seule clé d'API suffit pour avoir un agent
        prêt à travailler.
      </p>
      <p>Réglez d'abord l'affichage : chaque choix s'applique tout de suite et sera mémorisé.</p>
      {config ? (
        <>
          <ReglagesAdaptation config={config} setConfig={modifier} themes={themes} />
          <section aria-labelledby="titre-langue" className="carte-surface">
            <h2 id="titre-langue">Langue</h2>
            <Choix
              label="Langue de l'interface"
              valeur="fr"
              onChange={() => undefined}
              options={[
                {
                  id: "fr",
                  libelle: "Français",
                  aide: "Seule langue disponible pour l'instant ; d'autres viendront.",
                },
              ]}
            />
          </section>
        </>
      ) : erreur ? null : (
        <p>Chargement…</p>
      )}
      <Erreur message={erreur} />
      <ActionsEtape enCours={envoi} desactive={!config} />
    </Form>
  );
}

// --- Compte propriétaire (ADR 0038) -------------------------------------------------------

export function EtapeCompte({ apres }: { apres: () => void }) {
  const [mot, setMot] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);

  async function envoyer(e: FormEvent) {
    e.preventDefault();
    if (mot !== confirmation) {
      setErreur("Les deux saisies diffèrent.");
      return;
    }
    setEnvoi(true);
    try {
      await api.configurerAcces(mot);
      setErreur(null);
      apres();
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <form className="formulaire-connexion" onSubmit={(e) => void envoyer(e)}>
      <p>
        Ce mot de passe protège l'interface : vous seul pourrez commander vos agents. Une phrase de
        passe facile à retenir convient bien. Cette étape ne peut pas être passée.
      </p>
      <TextField className="champ" value={mot} onChange={setMot} isRequired type="password" autoFocus>
        <Label>Mot de passe</Label>
        <Input autoComplete="new-password" />
        <Text slot="description">12 caractères au moins.</Text>
        <FieldError className="champ-erreur" />
      </TextField>
      <TextField className="champ" value={confirmation} onChange={setConfirmation} isRequired type="password">
        <Label>Confirmation</Label>
        <Input autoComplete="new-password" />
        <FieldError className="champ-erreur" />
      </TextField>
      <Erreur message={erreur} />
      <ActionsEtape libelle="Créer le compte" enCours={envoi} />
    </form>
  );
}

// --- Machine et profil (EF-INS-05) --------------------------------------------------------

export function EtapeMachine({ suite }: PropsEtape) {
  const [info, setInfo] = useState<InfoMachine | null>(null);
  const [profil, setProfil] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);

  useEffect(() => {
    assistant
      .machine()
      .then((r) => {
        setInfo(r);
        setProfil(r.profil_actuel !== "auto" ? r.profil_actuel : r.proposition.profil);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  async function continuer(e: FormEvent) {
    e.preventDefault();
    setEnvoi(true);
    try {
      await assistant.profil(profil);
      await suite("faite");
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  if (!info) return erreur ? <Erreur message={erreur} /> : <p>Détection de la machine…</p>;
  const m = info.machine;
  const p = info.proposition;
  return (
    <Form onSubmit={(e) => void continuer(e)}>
      <section aria-labelledby="titre-detection" className="carte-surface">
        <h2 id="titre-detection">Machine détectée</h2>
        <dl className="details">
          <dt>Système</dt>
          <dd>
            {m.systeme_libelle} {m.version_systeme} ({m.architecture})
          </dd>
          <dt>Processeur</dt>
          <dd>
            {m.processeur}
            {m.coeurs_logiques ? `, ${m.coeurs_logiques} cœurs logiques` : ""}
          </dd>
          <dt>Mémoire vive</dt>
          <dd>{m.ram_go.toLocaleString("fr-FR")} Go</dd>
          <dt>Carte graphique</dt>
          <dd>
            {m.gpus.length
              ? m.gpus
                  .map((g) => `${g.nom}${g.memoire_go ? ` (${g.memoire_go.toLocaleString("fr-FR")} Go)` : ""}`)
                  .join(", ")
              : "Aucune adaptée aux modèles de langage"}
          </dd>
          <dt>Réseau</dt>
          <dd>{m.adresses.length ? m.adresses.join(", ") : "Aucune adresse réseau"}</dd>
        </dl>
      </section>
      <section aria-labelledby="titre-proposition" className="carte-surface">
        <h2 id="titre-proposition">Profil conseillé : {p.libelle}</h2>
        <ul>
          {p.raisons.map((r) => (
            <li key={r}>{r}</li>
          ))}
          <li>Agents conseillés en même temps : {p.agents_conseilles}.</li>
        </ul>
        {p.limites.length ? (
          <>
            <h3>Ce qui ne pourra pas tourner ici</h3>
            <ul>
              {p.limites.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          </>
        ) : (
          <p>Tout peut tourner sur cette machine.</p>
        )}
      </section>
      <Choix
        label="Profil matériel"
        valeur={profil}
        onChange={setProfil}
        options={info.profils.map((o) => ({
          id: o.id,
          libelle: o.id === p.profil ? `${o.libelle} (conseillé)` : o.libelle,
          aide: `${o.agents_conseilles} agent(s) en même temps.`,
        }))}
      />
      <Erreur message={erreur} />
      <ActionsEtape
        enCours={envoi}
        passer={() => void suite("passee").catch((e: Error) => setErreur(e.message))}
      />
    </Form>
  );
}

// --- Modèles de langage (EF-INS-03, 06) ---------------------------------------------------

function CleFournisseur({ f, apres }: { f: FournisseurModeles; apres: () => void }) {
  const [cle, setCle] = useState("");
  const [resultat, setResultat] = useState<Verification | null>(null);
  const [envoi, setEnvoi] = useState(false);

  async function verifier() {
    setEnvoi(true);
    setResultat(null);
    try {
      const r = await assistant.verifierCle(f.id, cle);
      setResultat(r);
      if (r.ok) {
        setCle("");
        apres();
      }
    } catch (exc) {
      setResultat({ ok: false, message: (exc as Error).message, aide: [], details: {} });
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <section aria-labelledby={`titre-${f.id}`} className="carte-surface fournisseur">
      <h3 id={`titre-${f.id}`}>
        {f.libelle}{" "}
        {f.configure ? <span className="pastille succes petit">Clé enregistrée</span> : null}
      </h3>
      <p className="petit">{f.aide}</p>
      <ChampTexte
        label={f.configure ? `Nouvelle clé ${f.libelle}` : `Clé d'API ${f.libelle}`}
        valeur={cle}
        onChange={setCle}
        secret
      />
      {f.page_cle ? (
        <p className="petit">
          <a href={f.page_cle} target="_blank" rel="noreferrer">
            Créer une clé chez {f.libelle.split(" ")[0]}
            <span className="visuellement-cache"> (nouvel onglet)</span>
          </a>
        </p>
      ) : null}
      <div className="actions">
        <Button className="bouton secondaire" onPress={() => void verifier()} isDisabled={envoi || !cle.trim()}>
          {envoi ? "Vérification…" : "Vérifier et enregistrer"}
        </Button>
        {f.configure ? (
          <Button
            className="bouton secondaire"
            onPress={() =>
              void assistant
                .oublierCle(f.id)
                .then(apres)
                .catch((e: Error) => setResultat({ ok: false, message: e.message, aide: [], details: {} }))
            }
            isDisabled={envoi}
          >
            Oublier la clé
          </Button>
        ) : null}
      </div>
      <ResultatVerification resultat={resultat} />
    </section>
  );
}

function ServeurLocal({ f, apres }: { f: FournisseurModeles; apres: () => void }) {
  const modele = f.modeles[0];
  const [adresse, setAdresse] = useState(modele?.point_acces ?? "http://127.0.0.1:11434/v1");
  const [identifiant, setIdentifiant] = useState(modele?.identifiant ?? "");
  const [resultat, setResultat] = useState<Verification | null>(null);
  const [envoi, setEnvoi] = useState(false);
  if (!modele) return null;

  async function verifier() {
    if (!modele) return;
    setEnvoi(true);
    setResultat(null);
    try {
      const r = await assistant.verifierLocal(modele.nom, adresse, identifiant);
      setResultat(r);
      if (r.ok) apres();
    } catch (exc) {
      setResultat({ ok: false, message: (exc as Error).message, aide: [], details: {} });
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <section aria-labelledby="titre-local" className="carte-surface fournisseur">
      <h3 id="titre-local">
        {f.libelle} {f.configure ? <span className="pastille succes petit">Vérifié</span> : null}
      </h3>
      <p className="petit">{f.aide}</p>
      <ChampTexte
        label="Adresse du serveur"
        valeur={adresse}
        onChange={setAdresse}
        aide="Ollama sur cette machine : http://127.0.0.1:11434/v1"
      />
      <ChampTexte label="Modèle" valeur={identifiant} onChange={setIdentifiant} aide="Par exemple qwen3:8b" />
      <div className="actions">
        <Button className="bouton secondaire" onPress={() => void verifier()} isDisabled={envoi}>
          {envoi ? "Vérification…" : "Vérifier le serveur"}
        </Button>
      </div>
      <ResultatVerification resultat={resultat} />
    </section>
  );
}

export function EtapeModeles({ suite }: PropsEtape) {
  const [donnees, setDonnees] = useState<Awaited<ReturnType<typeof assistant.modeles>> | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);

  const charger = () =>
    assistant
      .modeles()
      .then(setDonnees)
      .catch((e: Error) => setErreur(e.message));
  useEffect(() => {
    void charger();
  }, []);

  async function continuer(e: FormEvent) {
    e.preventDefault();
    if (!donnees?.utilisables.length) {
      setErreur(
        "Aucun modèle utilisable : vérifiez au moins une clé ou un serveur local, ou passez l'étape pour y revenir plus tard.",
      );
      return;
    }
    setEnvoi(true);
    try {
      await assistant.affecter();
      await suite("faite");
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  if (!donnees) return erreur ? <Erreur message={erreur} /> : <p>Chargement…</p>;
  return (
    <Form onSubmit={(e) => void continuer(e)}>
      <p>
        Une seule clé suffit pour commencer. Chaque clé est essayée tout de suite, sans frais, puis rangée
        dans le coffre ({donnees.coffre}), jamais dans les fichiers de configuration.
      </p>
      <h2>Modèles locaux</h2>
      <ModelesLocauxProposes apres={() => void charger()} />
      <h2>Fournisseurs</h2>
      {donnees.fournisseurs.map((f) =>
        f.id === "compatible-openai" ? (
          <ServeurLocal key={f.id} f={f} apres={() => void charger()} />
        ) : (
          <CleFournisseur key={f.id} f={f} apres={() => void charger()} />
        ),
      )}
      <p role="status" className="petit">
        {donnees.utilisables.length
          ? `Modèles utilisables : ${donnees.utilisables.join(", ")}. Ils seront répartis entre les niveaux léger, standard et expert.`
          : "Aucun modèle utilisable pour l'instant."}
      </p>
      <Erreur message={erreur} />
      <ActionsEtape
        enCours={envoi}
        passer={() => void suite("passee").catch((e: Error) => setErreur(e.message))}
      />
    </Form>
  );
}

// --- Premier agent ------------------------------------------------------------------------

export function EtapeAgent({ suite }: PropsEtape) {
  const [agents, setAgents] = useState<string[] | null>(null);
  const [nom, setNom] = useState("principal");
  const [titre, setTitre] = useState("");
  const [description, setDescription] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);

  useEffect(() => {
    assistant
      .agents()
      .then((r) => setAgents(r.agents))
      .catch((e: Error) => setErreur(e.message));
  }, []);

  async function continuer(e: FormEvent) {
    e.preventDefault();
    setEnvoi(true);
    try {
      if (!agents?.length) await assistant.creerAgent(nom.trim(), titre, description);
      await suite("faite");
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  if (agents === null) return erreur ? <Erreur message={erreur} /> : <p>Chargement…</p>;
  return (
    <Form onSubmit={(e) => void continuer(e)}>
      {agents.length ? (
        <p>
          Agent{agents.length > 1 ? "s" : ""} déjà créé{agents.length > 1 ? "s" : ""} : {agents.join(", ")}. Vous
          pourrez en ajouter depuis la page « Agents ».
        </p>
      ) : (
        <>
          <p>
            Un agent travaille sur les cartes de son kanban. Il démarre dès sa création ; vous pourrez en créer
            d'autres plus tard.
          </p>
          <ChampTexte
            label="Nom de l'agent"
            valeur={nom}
            onChange={setNom}
            requis
            aide="Minuscules, chiffres, « - » ou « _ » ; il sert de nom de dossier."
          />
          <ChampTexte label="Titre" valeur={titre} onChange={setTitre} aide="Par exemple : Assistant de recherche" />
          <ChampTexte
            label="Description"
            valeur={description}
            onChange={setDescription}
            multiligne
            aide="Ce qu'il doit faire, en quelques phrases."
          />
        </>
      )}
      <Erreur message={erreur} />
      <ActionsEtape
        libelle={agents.length ? "Continuer" : "Créer l'agent"}
        enCours={envoi}
        passer={() => void suite("passee").catch((e: Error) => setErreur(e.message))}
      />
    </Form>
  );
}

// --- Telegram -----------------------------------------------------------------------------

type Personne = { id: number; nom: string; pseudo: string | null };

export function EtapeTelegram({ suite }: PropsEtape) {
  const [jeton, setJeton] = useState("");
  const [bot, setBot] = useState<Verification | null>(null);
  const [recherche, setRecherche] = useState<Verification | null>(null);
  const [choisi, setChoisi] = useState("");
  const [manuel, setManuel] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const personnes = (recherche?.details.personnes as Personne[] | undefined) ?? [];

  async function verifier() {
    setEnvoi(true);
    setBot(null);
    try {
      const r = await assistant.verifierTelegram(jeton);
      setBot(r);
      if (r.ok) setJeton("");
    } catch (exc) {
      setBot({ ok: false, message: (exc as Error).message, aide: [], details: {} });
    } finally {
      setEnvoi(false);
    }
  }

  async function chercher() {
    setEnvoi(true);
    try {
      const r = await assistant.chercherTelegram();
      setRecherche(r);
      const premiers = (r.details.personnes as Personne[] | undefined) ?? [];
      if (premiers.length === 1 && premiers[0]) setChoisi(String(premiers[0].id));
    } catch (exc) {
      setRecherche({ ok: false, message: (exc as Error).message, aide: [], details: {} });
    } finally {
      setEnvoi(false);
    }
  }

  async function continuer(e: FormEvent) {
    e.preventDefault();
    const id = Number((manuel || choisi).trim());
    if (!Number.isInteger(id) || id <= 0) {
      setErreur("Choisissez votre compte dans la liste, ou saisissez votre identifiant numérique.");
      return;
    }
    setEnvoi(true);
    try {
      await assistant.activerTelegram([id]);
      await suite("faite");
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <Form onSubmit={(e) => void continuer(e)}>
      <p>
        Facultatif : Estran vous écrit sur Telegram (approbations, alertes) et vous pouvez lui répondre de partout.
        Il faut un bot à vous :
      </p>
      <ol>
        <li>Dans Telegram, ouvrez une conversation avec @BotFather.</li>
        <li>Envoyez /newbot, choisissez un nom puis un identifiant finissant par « bot ».</li>
        <li>Copiez le jeton qu'il vous donne et collez-le ci-dessous.</li>
      </ol>
      <ChampTexte label="Jeton du bot" valeur={jeton} onChange={setJeton} secret />
      <div className="actions">
        <Button className="bouton secondaire" onPress={() => void verifier()} isDisabled={envoi || !jeton.trim()}>
          Vérifier le jeton
        </Button>
      </div>
      <ResultatVerification resultat={bot} />
      {bot?.ok ? (
        <section aria-labelledby="titre-proprietaire" className="carte-surface">
          <h2 id="titre-proprietaire">Votre compte Telegram</h2>
          <p>Seuls les comptes autorisés peuvent commander Estran.</p>
          <div className="actions">
            <Button className="bouton secondaire" onPress={() => void chercher()} isDisabled={envoi}>
              Chercher mon identifiant
            </Button>
          </div>
          <ResultatVerification resultat={recherche?.ok ? null : recherche} />
          {personnes.length ? (
            <Choix
              label="Compte autorisé"
              valeur={choisi}
              onChange={(v) => {
                setChoisi(v);
                setManuel("");
              }}
              options={personnes.map((p) => ({
                id: String(p.id),
                libelle: `${p.nom}${p.pseudo ? ` (@${p.pseudo})` : ""}`,
                aide: `Identifiant ${p.id}`,
              }))}
            />
          ) : null}
          <ChampTexte
            label="Ou identifiant numérique"
            valeur={manuel}
            onChange={(v) => {
              setManuel(v);
              if (v.trim()) setChoisi("");
            }}
            aide="Donné par exemple par @userinfobot."
          />
        </section>
      ) : null}
      <Erreur message={erreur} />
      <ActionsEtape
        libelle="Activer Telegram"
        enCours={envoi}
        desactive={!bot?.ok}
        passer={() => void suite("passee").catch((e: Error) => setErreur(e.message))}
      />
    </Form>
  );
}

// --- Première source de documents ---------------------------------------------------------

export function EtapeSource({ suite }: PropsEtape) {
  const [agents, setAgents] = useState<string[]>([]);
  const [agent, setAgent] = useState("");
  const [chemin, setChemin] = useState("");
  const [resultat, setResultat] = useState<Verification | null>(null);
  const [ajoutee, setAjoutee] = useState(false);
  const [indexation, setIndexation] = useState<{ etat: string; message?: string } | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);

  useEffect(() => {
    assistant
      .agents()
      .then((r) => {
        setAgents(r.agents);
        setAgent(r.agents[0] ?? "");
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  useEffect(() => {
    if (!ajoutee) return;
    let actif = true;
    let id = 0;
    const suivre = () =>
      assistant
        .indexation()
        .then((r) => {
          if (!actif) return;
          setIndexation(r);
          if (r.etat === "terminee" || r.etat === "erreur") {
            window.clearInterval(id);
          }
        })
        .catch(() => undefined);
    void suivre();
    id = window.setInterval(() => void suivre(), 2000);
    return () => {
      actif = false;
      window.clearInterval(id);
    };
  }, [ajoutee]);

  async function verifier() {
    setEnvoi(true);
    try {
      setResultat(await assistant.verifierSource(chemin));
    } catch (exc) {
      setResultat({ ok: false, message: (exc as Error).message, aide: [], details: {} });
    } finally {
      setEnvoi(false);
    }
  }

  async function ajouter() {
    setEnvoi(true);
    try {
      await assistant.ajouterSource(agent, chemin);
      setAjoutee(true);
      setErreur(null);
    } catch (exc) {
      setErreur((exc as Error).message);
    } finally {
      setEnvoi(false);
    }
  }

  if (!agents.length) {
    return (
      <div>
        <p>Il faut d'abord un agent pour lui donner des documents. Passez cette étape, vous y reviendrez.</p>
        <Erreur message={erreur} />
        <ActionsEtape
          formulaire={false}
          libelle="Passer cette étape"
          onContinuer={() => void suite("passee").catch((e: Error) => setErreur(e.message))}
        />
      </div>
    );
  }
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        void suite("faite").catch((e: Error) => setErreur(e.message));
      }}
    >
      <p>
        Facultatif : un dossier de documents (notes, documentation, code) que l'agent pourra consulter. Il est indexé
        sur cette machine ; rien ne part ailleurs.
      </p>
      {agents.length > 1 ? (
        <Liste label="Agent" options={agents.map((a) => ({ id: a, libelle: a }))} valeur={agent} onChange={setAgent} />
      ) : null}
      <ChampTexte
        label="Dossier"
        valeur={chemin}
        onChange={(v) => {
          setChemin(v);
          setResultat(null);
        }}
        aide="Chemin complet sur la machine d'Estran, par exemple /home/moi/Documents/notes."
      />
      <div className="actions">
        <Button className="bouton secondaire" onPress={() => void verifier()} isDisabled={envoi || !chemin.trim()}>
          Vérifier le dossier
        </Button>
        <Button
          className="bouton secondaire"
          onPress={() => void ajouter()}
          isDisabled={envoi || ajoutee || !resultat?.ok}
        >
          Ajouter et indexer
        </Button>
      </div>
      <ResultatVerification resultat={resultat} />
      {ajoutee ? (
        <p role="status" className={`message ${indexation?.etat === "erreur" ? "erreur" : "info"}`}>
          {indexation?.message ?? "Indexation lancée…"} L'indexation continue en arrière-plan si vous poursuivez.
        </p>
      ) : null}
      <Erreur message={erreur} />
      <ActionsEtape
        desactive={!ajoutee}
        passer={() => void suite("passee").catch((e: Error) => setErreur(e.message))}
      />
    </Form>
  );
}
