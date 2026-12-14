// Assistant de premier lancement (EF-INS-03 à 06, EF-INS-09, EF-THM-11, ET-PLT-06, ADR 0043).
//
// Une étape par écran, avec la liste des étapes (faite, passée, à faire) pour s'y repérer et
// revenir en arrière. Le titre de l'étape reçoit le focus à chaque changement, pour les lecteurs
// d'écran et la navigation au clavier.

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Button } from "react-aria-components";
import { assistant } from "../api";
import type { EtatAssistant, StatutEtape } from "../api";
import { ChampTexte, Choix } from "../composants/Champs";
import { ActionsEtape, Erreur } from "./communs";
import { EtapeAccueil, EtapeAgent, EtapeCompte, EtapeMachine, EtapeModeles, EtapeSource, EtapeTelegram } from "./Etapes";
import { EtapeDonnees } from "./EtapeDonnees";
import { Restauration } from "./Restauration";

const LIBELLES_STATUTS: Record<StatutEtape, string> = {
  a_faire: "à faire",
  faite: "faite",
  passee: "passée",
};
const FIN = "fin";

function EnTete() {
  return (
    <p className="marque">
      <span className="marque-nom">Estran</span>
      <span className="petit attenue"> · configuration</span>
    </p>
  );
}

/** Installation sans écran : code affiché sur la machine (EF-INS-09, ET-PLT-06). */
export function EcranCode({ apres }: { apres: () => void }) {
  const [code, setCode] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);

  useEffect(() => {
    document.title = "Code d'accès – Estran";
  }, []);

  async function envoyer(e: FormEvent) {
    e.preventDefault();
    setEnvoi(true);
    try {
      await assistant.code(code);
      apres();
    } catch (exc) {
      setErreur((exc as Error).message);
      setCode("");
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <main id="contenu" className="portail">
      <EnTete />
      <h1>Code d'accès</h1>
      <p>
        Saisissez le code affiché sur la machine d'Estran, dans la console qui a lancé « estran assistant --reseau » ou
        dans le journal du service. Il ne sert qu'une fois.
      </p>
      <form className="formulaire-connexion" onSubmit={(e) => void envoyer(e)}>
        <ChampTexte label="Code" valeur={code} onChange={setCode} requis autoFocus aide="Huit caractères, par exemple 4F7K-2QXM." />
        <Erreur message={erreur} />
        <ActionsEtape libelle="Ouvrir l'assistant" enCours={envoi} />
      </form>
    </main>
  );
}

function EtapeDepart({
  suite,
  restaurer,
}: {
  suite: (statut: "faite" | "passee") => Promise<void>;
  restaurer: () => void;
}) {
  const [choix, setChoix] = useState("nouvelle");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (choix === "restaurer") restaurer();
        else void suite("faite");
      }}
    >
      <Choix
        label="Que voulez-vous faire ?"
        valeur={choix}
        onChange={setChoix}
        options={[
          { id: "nouvelle", libelle: "Nouvelle installation", aide: "Configurer Estran pas à pas." },
          {
            id: "restaurer",
            libelle: "Restaurer une installation existante",
            aide: "Reprendre agents, mémoire et configuration depuis un dépôt GitHub, un dossier ou une archive d'export.",
          },
        ]}
      />
      <ActionsEtape />
    </form>
  );
}

function Recapitulatif({
  etat,
  refaire,
  terminer,
}: {
  etat: EtatAssistant;
  refaire: (etape: string) => void;
  terminer: () => Promise<void>;
}) {
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  return (
    <div>
      {etat.restauree ? <p>L'installation a été restaurée depuis sa sauvegarde.</p> : null}
      <ul className="recapitulatif">
        {etat.etapes.map((e) => (
          <li key={e.id}>
            <span className={`pastille ${e.statut === "faite" ? "succes" : "attenue"}`}>
              {LIBELLES_STATUTS[e.statut]}
            </span>{" "}
            {e.titre}
            {e.statut !== "faite" && e.passable ? (
              <>
                {" "}
                <Button className="bouton secondaire petit-bouton" onPress={() => refaire(e.id)}>
                  Faire maintenant<span className="visuellement-cache"> : {e.titre}</span>
                </Button>
              </>
            ) : null}
          </li>
        ))}
      </ul>
      {etat.passees.length ? (
        <p className="petit">Les étapes passées se reprennent à tout moment depuis la page « Configuration ».</p>
      ) : null}
      {etat.reseau ? (
        <p className="message info">
          En terminant, l'accès depuis le réseau se ferme. Ensuite, l'interface ne répond que sur la machine elle-même :
          depuis un autre appareil, passez par un tunnel SSH, par exemple{" "}
          <code>ssh -L 8765:127.0.0.1:8765 utilisateur@machine</code>, puis ouvrez http://127.0.0.1:8765.
        </p>
      ) : null}
      <Erreur message={erreur} />
      <ActionsEtape
        formulaire={false}
        libelle="Terminer et ouvrir Estran"
        enCours={envoi}
        onContinuer={() => {
          setEnvoi(true);
          terminer()
            .catch((e: Error) => setErreur(e.message))
            .finally(() => setEnvoi(false));
        }}
      />
    </div>
  );
}

export function Assistant({
  etat: initial,
  actualiser,
}: {
  etat: EtatAssistant;
  /** Relit la session et l'état de l'assistant (après le compte, à la fin). */
  actualiser: () => void;
}) {
  const [etat, setEtat] = useState(initial);
  const [etape, setEtape] = useState<string>(initial.courante ?? FIN);
  const precInitial = useRef(initial);
  const [restauration, setRestauration] = useState(false);
  const [ferme, setFerme] = useState(false);
  const titre = useRef<HTMLHeadingElement>(null);
  const premier = useRef(true);

  useEffect(() => {
    const prec = precInitial.current;
    precInitial.current = initial;
    setEtat(initial);
    setEtape((courante) => {
      if (prec.etapes.length === 0 && initial.etapes.length > 0) {
        return initial.courante ?? FIN;
      }
      const valide = courante === FIN || initial.etapes.some((e) => e.id === courante);
      if (!valide) return initial.courante ?? FIN;
      const avant = prec.etapes.find((e) => e.id === courante);
      const apres = initial.etapes.find((e) => e.id === courante);
      if (avant?.statut !== "faite" && apres?.statut === "faite") {
        return initial.courante ?? FIN;
      }
      return courante;
    });
  }, [initial]);

  const info = etat.etapes.find((e) => e.id === etape);
  const intitule = ferme
    ? "Configuration terminée"
    : restauration
      ? "Restaurer une installation"
      : (info?.titre ?? "Récapitulatif");
  const rang = info ? etat.etapes.indexOf(info) + 1 : etat.etapes.length;

  useEffect(() => {
    document.title = `${intitule} – Configuration d'Estran`;
    if (premier.current) {
      premier.current = false;
      return;
    }
    titre.current?.focus();
  }, [intitule]);

  async function suite(statut: "faite" | "passee") {
    const nouvel = await assistant.marquer(etape, statut);
    setEtat(nouvel);
    // Étape suivante à faire après celle-ci, sinon la première restante, sinon le récapitulatif.
    const ordre = nouvel.etapes.map((e) => e.id);
    const apres = nouvel.etapes.slice(ordre.indexOf(etape) + 1).find((e) => e.statut === "a_faire");
    setEtape(apres?.id ?? nouvel.courante ?? FIN);
  }

  async function refaire(id: string) {
    setEtat(await assistant.marquer(id, "a_faire"));
    setEtape(id);
  }

  async function terminer() {
    const fin = await assistant.terminer();
    if (fin.reseau_ferme) setFerme(true);
    else actualiser();
  }

  const accessible = (id: string) => etat.compte_configure || id === "accueil" || id === "compte";

  let contenu;
  if (ferme) {
    contenu = (
      <p className="message succes" role="status">
        Estran est configuré et l'accès depuis le réseau est fermé. Retrouvez l'interface sur la machine elle-même, ou
        par un tunnel SSH vers le port 8765.
      </p>
    );
  } else if (restauration) {
    contenu = (
      <Restauration
        annuler={() => setRestauration(false)}
        fini={() => {
          setRestauration(false);
          void assistant.etat().then((e) => {
            setEtat(e);
            setEtape(e.courante ?? FIN);
          });
        }}
      />
    );
  } else if (etape === "accueil") contenu = <EtapeAccueil suite={suite} />;
  else if (etape === "compte") contenu = <EtapeCompte apres={actualiser} />;
  else if (etape === "donnees") contenu = <EtapeDonnees suite={suite} />;
  else if (etape === "depart") contenu = <EtapeDepart suite={suite} restaurer={() => setRestauration(true)} />;
  else if (etape === "machine") contenu = <EtapeMachine suite={suite} />;
  else if (etape === "modeles") contenu = <EtapeModeles suite={suite} />;
  else if (etape === "agent") contenu = <EtapeAgent suite={suite} />;
  else if (etape === "telegram") contenu = <EtapeTelegram suite={suite} />;
  else if (etape === "source") contenu = <EtapeSource suite={suite} />;
  else contenu = <Recapitulatif etat={etat} refaire={(id) => void refaire(id)} terminer={terminer} />;

  return (
    <div className="assistant">
      <a className="evitement" href="#contenu">
        Aller au contenu
      </a>
      <header className="entete">
        <EnTete />
      </header>
      <div className="assistant-corps">
        <nav aria-label="Étapes de la configuration" className="assistant-etapes">
          <ol>
            {etat.etapes.map((e) => (
              <li key={e.id}>
                <Button
                  className="etape-lien"
                  aria-current={e.id === etape && !restauration ? "step" : undefined}
                  isDisabled={ferme || !accessible(e.id) || (e.id === "compte" && etat.compte_configure)}
                  onPress={() => {
                    setRestauration(false);
                    setEtape(e.id);
                  }}
                >
                  <span className={`etape-marque ${e.statut}`} aria-hidden="true">
                    {e.statut === "faite" ? "✓" : e.statut === "passee" ? "–" : ""}
                  </span>
                  <span>
                    {e.titre}
                    <span className="visuellement-cache"> ({LIBELLES_STATUTS[e.statut]})</span>
                  </span>
                </Button>
              </li>
            ))}
            <li>
              <Button
                className="etape-lien"
                aria-current={etape === FIN && !restauration ? "step" : undefined}
                isDisabled={ferme || !etat.compte_configure}
                onPress={() => {
                  setRestauration(false);
                  setEtape(FIN);
                }}
              >
                <span className="etape-marque" aria-hidden="true" />
                <span>Récapitulatif</span>
              </Button>
            </li>
          </ol>
        </nav>
        <main id="contenu" className="assistant-contenu" aria-labelledby="titre-etape">
          <p className="petit attenue">
            {info && !restauration && !ferme ? `Étape ${rang} sur ${etat.etapes.length}` : "Configuration d'Estran"}
          </p>
          <h1 id="titre-etape" ref={titre} tabIndex={-1}>
            {intitule}
          </h1>
          {contenu}
        </main>
      </div>
    </div>
  );
}
