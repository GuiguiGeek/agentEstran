// Portail d'accès (EF-TDB-07, ADR 0038) : vérifie la session avant de monter l'application.
// Sans mot de passe encore, propose de le créer ; sinon, formulaire de connexion. Toute
// réponse 401 de l'API (session expirée, mot de passe changé ailleurs) y ramène.

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Button, FieldError, Input, Label, Text, TextField } from "react-aria-components";
import { api, assistant } from "./api";
import type { EtatAssistant, Session } from "./api";
import { Assistant, EcranCode } from "./assistant/Assistant";
import { clesPossibles, connecterAvecCle } from "./webauthn";

type Acces = { authentification: boolean; deconnecter: () => Promise<void> };
const ContexteAcces = createContext<Acces>({ authentification: false, deconnecter: async () => {} });

export function useAcces(): Acces {
  return useContext(ContexteAcces);
}

export function Portail({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [etatAssistant, setEtatAssistant] = useState<EtatAssistant | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  const verifier = useCallback(() => {
    // L'assistant de premier lancement passe avant tout (ADR 0043) ; une API sans lui le dit
    // terminé.
    Promise.all([api.session(), assistant.etat().catch(() => null)])
      .then(([s, a]) => {
        setSession(s);
        setEtatAssistant(a);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  useEffect(() => {
    verifier();
    window.addEventListener("estran:session", verifier);
    return () => window.removeEventListener("estran:session", verifier);
  }, [verifier]);

  const deconnecter = useCallback(async () => {
    await api.deconnecter().catch(() => undefined);
    verifier();
  }, [verifier]);

  const enCours = etatAssistant && etatAssistant.disponible && !etatAssistant.termine;
  if (!erreur && enCours && etatAssistant.invitation_requise) {
    return <EcranCode apres={verifier} />;
  }
  if (!erreur && enCours && (!etatAssistant.compte_configure || session?.connecte)) {
    return <Assistant etat={etatAssistant} actualiser={verifier} />;
  }
  if (session?.connecte) {
    return (
      <ContexteAcces.Provider value={{ authentification: session.authentification, deconnecter }}>
        {children}
      </ContexteAcces.Provider>
    );
  }
  return (
    <main id="contenu" className="portail">
      <p className="marque">
        <span className="marque-nom">Estran</span>
        <span className="petit attenue"> · agent autonome</span>
      </p>
      {erreur ? (
        <p className="message erreur" role="alert">
          Interface injoignable : {erreur}
        </p>
      ) : session === null ? (
        <p>Vérification de la session…</p>
      ) : (
        <Connexion premiere={!session.configure} apres={verifier} />
      )}
    </main>
  );
}

function Connexion({ premiere, apres }: { premiere: boolean; apres: () => void }) {
  const [mot, setMot] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const titre = useRef<HTMLHeadingElement>(null);
  const intitule = premiere ? "Créer le mot de passe de l'interface" : "Connexion";

  useEffect(() => {
    document.title = `${intitule} – Estran`;
  }, [intitule]);

  async function envoyer(e: FormEvent) {
    e.preventDefault();
    if (premiere && mot !== confirmation) {
      setErreur("Les deux saisies diffèrent.");
      return;
    }
    setEnvoi(true);
    try {
      await (premiere ? api.configurerAcces(mot) : api.connecter(mot));
      setErreur(null);
      apres();
    } catch (exc) {
      setErreur((exc as Error).message);
      setMot("");
      setConfirmation("");
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <>
      <h1 ref={titre}>{intitule}</h1>
      {premiere ? (
        <p>
          Premier lancement : choisissez le mot de passe qui protégera l'interface (12 caractères au
          moins ; une phrase de passe convient bien). Il se change ensuite avec{" "}
          <code>estran interface --mot-de-passe</code>.
        </p>
      ) : null}
      <form className="formulaire-connexion" onSubmit={(e) => void envoyer(e)}>
        <TextField className="champ" value={mot} onChange={setMot} isRequired type="password" autoFocus>
          <Label>Mot de passe</Label>
          <Input autoComplete={premiere ? "new-password" : "current-password"} />
          {premiere ? <Text slot="description">12 caractères au moins.</Text> : null}
          <FieldError className="champ-erreur" />
        </TextField>
        {premiere ? (
          <TextField className="champ" value={confirmation} onChange={setConfirmation} isRequired type="password">
            <Label>Confirmation</Label>
            <Input autoComplete="new-password" />
            <FieldError className="champ-erreur" />
          </TextField>
        ) : null}
        {erreur ? (
          <p className="message erreur" role="alert">
            {erreur}
          </p>
        ) : null}
        <Button type="submit" className="bouton" isDisabled={envoi}>
          {premiere ? "Créer et se connecter" : "Se connecter"}
        </Button>
      </form>
      {premiere ? null : <ConnexionCle apres={apres} />}
    </>
  );
}

function ConnexionCle({ apres }: { apres: () => void }) {
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const { possible, conseil } = clesPossibles();
  return (
    <section aria-labelledby="titre-cle" className="connexion-cle">
      <h2 id="titre-cle">Clé d'accès</h2>
      {possible ? (
        <Button
          className="bouton secondaire"
          isDisabled={envoi}
          onPress={() => {
            setEnvoi(true);
            connecterAvecCle()
              .then(() => {
                setErreur(null);
                apres();
              })
              .catch((e: Error) => setErreur(e.name === "NotAllowedError" ? "Connexion annulée ou refusée." : e.message))
              .finally(() => setEnvoi(false));
          }}
        >
          Se connecter avec une clé d'accès
        </Button>
      ) : (
        <p className="petit attenue">{conseil}</p>
      )}
      {erreur ? (
        <p className="message erreur" role="alert">
          {erreur}
        </p>
      ) : null}
    </section>
  );
}
