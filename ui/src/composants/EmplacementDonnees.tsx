// Emplacement des données (ADR 0077) : où Estran range tout (configuration, bases, mémoire,
// sauvegardes, journaux), un bouton pour ouvrir ce dossier, et le déplacement vers un autre
// dossier ou disque. Le déplacement se fait Estran arrêté : on vérifie le dossier choisi
// (vide, accessible, assez de place), puis Estran s'arrête, copie, vérifie et redémarre.
// Utilisé par la page « Emplacement des données » et par l'assistant de premier lancement.

import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Form } from "react-aria-components";
import { dateLisible, emplacement, taille } from "../api";
import type { EtatEmplacement, VerificationEmplacement } from "../api";
import { ChampTexte, Choix } from "./Champs";
import { MessageErreur } from "./Erreur";

const AUTRE = "autre";
const ATTENTE_REDEMARRAGE_MS = 3000;

function exemple(systeme: string): string {
  if (systeme === "windows") return "D:\\Estran";
  if (systeme === "macos") return "/Volumes/Disque/Estran";
  return "/mnt/disque/estran";
}

/** Attend que l'API réponde de nouveau, puis recharge la page. */
function attendreRedemarrage() {
  const essayer = () => {
    emplacement
      .etat()
      .then(() => window.location.reload())
      .catch(() => window.setTimeout(essayer, ATTENTE_REDEMARRAGE_MS));
  };
  window.setTimeout(essayer, ATTENTE_REDEMARRAGE_MS * 2);
}

export function EmplacementDonnees({
  assistant = false,
  apresChoix,
  onDemande,
}: {
  /** Dans l'assistant : texte d'introduction adapté, pas de titres de section. */
  assistant?: boolean;
  /** Appelé quand le déplacement est demandé (l'assistant marque alors l'étape). */
  apresChoix?: () => Promise<void>;
  /** Appelé une fois le déplacement demandé (Estran va redémarrer). */
  onDemande?: () => void;
}) {
  const [etat, setEtat] = useState<EtatEmplacement | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [choix, setChoix] = useState<string>(AUTRE);
  const [saisie, setSaisie] = useState("");
  const [verification, setVerification] = useState<VerificationEmplacement | null>(null);
  const [enCours, setEnCours] = useState(false);
  const [redemarrage, setRedemarrage] = useState<EtatEmplacement["redemarrage"] | null>(null);
  const [ouverture, setOuverture] = useState<string | null>(null);
  const resultat = useRef<HTMLDivElement>(null);

  const charger = useCallback(() => {
    emplacement
      .etat()
      .then((e) => {
        setEtat(e);
        setErreur(null);
        setChoix((c) => (c === AUTRE ? (e.propositions[0]?.chemin ?? AUTRE) : c));
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  useEffect(charger, [charger]);

  const chemin = choix === AUTRE ? saisie.trim() : choix;

  async function verifier() {
    setEnCours(true);
    setErreur(null);
    setVerification(null);
    try {
      setVerification(await emplacement.verifier(chemin));
      window.setTimeout(() => resultat.current?.focus(), 0);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(false);
    }
  }

  async function deplacer() {
    if (!verification) return;
    setEnCours(true);
    setErreur(null);
    try {
      if (apresChoix) await apresChoix();
      const r = await emplacement.deplacer(verification.cible);
      setRedemarrage(r.redemarrage);
      onDemande?.();
      if (r.redemarrage !== "manuel") attendreRedemarrage();
    } catch (e) {
      setErreur((e as Error).message);
      setEnCours(false);
    }
  }

  async function annuler() {
    try {
      await emplacement.annuler();
      charger();
    } catch (e) {
      setErreur((e as Error).message);
    }
  }

  async function ouvrir() {
    setOuverture(null);
    try {
      const r = await emplacement.ouvrir();
      setOuverture(`Dossier ouvert sur la machine d'Estran : ${r.ouvert}`);
    } catch (e) {
      setOuverture((e as Error).message);
    }
  }

  if (redemarrage) {
    return (
      <div className="message info" role="status">
        <p>
          <strong>Déplacement demandé vers {verification?.cible}.</strong>
        </p>
        {redemarrage === "manuel" ? (
          <p>
            Arrêtez puis relancez Estran : le déplacement se fera au lancement, avant que les agents
            reprennent.
          </p>
        ) : (
          <p>
            Estran s'arrête, copie et vérifie les données, puis redémarre. Selon leur taille, cela
            prend de quelques secondes à quelques minutes ; la page se rechargera d'elle-même.
          </p>
        )}
      </div>
    );
  }

  if (!etat) {
    return erreur ? <MessageErreur message={erreur} /> : <p>Lecture de l'emplacement…</p>;
  }

  const options = [
    ...etat.propositions.map((p) => ({
      id: p.chemin,
      libelle: p.chemin,
      aide: `${p.libelle} · ${taille(p.libre_octets)} libres`,
    })),
    { id: AUTRE, libelle: "Autre dossier", aide: "Saisissez le chemin complet." },
  ];

  return (
    <>
      {assistant ? (
        <p>
          Estran range ici sa configuration, ses bases, la mémoire des agents, les sauvegardes et
          les journaux. Ces données grossissent avec le temps (documents indexés, modèles locaux) :
          si ce disque a peu de place, choisissez-en un autre maintenant.
        </p>
      ) : null}

      <section aria-labelledby="titre-emplacement-actuel" className="carte-surface">
        <h2 id="titre-emplacement-actuel">Emplacement actuel</h2>
        <p>
          <code className="chemin">{etat.dossier}</code>
        </p>
        <p className="petit">
          {taille(etat.taille_octets)} en {etat.fichiers.toLocaleString("fr-FR")} fichiers ·{" "}
          {taille(etat.libre_octets)} libres sur ce disque
        </p>
        {etat.choisi ? (
          <p className="petit attenue">
            Le dossier par défaut, {etat.defaut}, ne garde qu'un renvoi vers celui-ci.
          </p>
        ) : null}
        <div className="actions">
          <Button className="bouton secondaire" onPress={() => void ouvrir()}>
            Ouvrir le dossier
          </Button>
        </div>
        {ouverture ? (
          <p className="petit" role="status">
            {ouverture}
          </p>
        ) : null}
        {etat.dernier ? (
          <p className={`message ${etat.dernier.ok ? "succes" : "erreur"}`}>
            Dernier déplacement, {dateLisible(etat.dernier.le)} : {etat.dernier.message}
            {etat.dernier.restes.length ? (
              <>
                {" "}
                À supprimer : {etat.dernier.restes.join(", ")}.
              </>
            ) : null}
          </p>
        ) : null}
        {etat.demande ? (
          <div className="message info">
            <p>
              Déplacement vers <code>{etat.demande.cible}</code> prévu au prochain lancement
              d'Estran.
            </p>
            <Button className="bouton secondaire petit-bouton" onPress={() => void annuler()}>
              Annuler ce déplacement
            </Button>
          </div>
        ) : null}
      </section>

      <section aria-labelledby="titre-emplacement-deplacer" className="carte-surface">
        <h2 id="titre-emplacement-deplacer">Déplacer les données</h2>
        {!etat.modifiable ? (
          <p>{etat.raison}</p>
        ) : (
          <Form
            onSubmit={(e) => {
              e.preventDefault();
              void verifier();
            }}
          >
            <Choix
              label="Nouvel emplacement"
              valeur={choix}
              onChange={(v) => {
                setChoix(v);
                setVerification(null);
              }}
              options={options}
            />
            {choix === AUTRE ? (
              <ChampTexte
                label="Dossier"
                valeur={saisie}
                onChange={(v) => {
                  setSaisie(v);
                  setVerification(null);
                }}
                requis
                aide={`Chemin complet, par exemple ${exemple(etat.systeme)}. Un dossier vide ou qui n'existe pas encore ; un disque seul (D:) devient ${exemple(etat.systeme)}.`}
              />
            ) : null}
            <div className="actions">
              <Button type="submit" className="bouton secondaire" isDisabled={enCours || !chemin}>
                {enCours && !verification ? "Vérification…" : "Vérifier ce dossier"}
              </Button>
            </div>
          </Form>
        )}
        {erreur ? <MessageErreur message={erreur} /> : null}
        <div ref={resultat} tabIndex={-1} role="status" className="resultat-verification">
          {verification ? (
            verification.ok ? (
              <div className="message succes">
                <p>
                  <span aria-hidden="true">✓ </span>
                  <code>{verification.cible}</code> convient : {taille(verification.taille_octets)} à
                  copier, {taille(verification.libre_octets)} libres.
                </p>
                {verification.avertissements.map((a) => (
                  <p key={a} className="petit">
                    {a}
                  </p>
                ))}
                <p>
                  Estran va s'arrêter (les agents aussi), copier toutes ses données, vérifier la
                  copie, puis supprimer l'ancien dossier et redémarrer. En cas de problème avant la
                  fin de la copie, rien ne change.
                </p>
                <Button className="bouton" isDisabled={enCours} onPress={() => void deplacer()}>
                  {enCours ? "Un instant…" : "Déplacer les données ici"}
                </Button>
              </div>
            ) : (
              <div className="message erreur">
                <p>
                  <span aria-hidden="true">✗ </span>
                  <code>{verification.cible}</code> ne convient pas :
                </p>
                <ul>
                  {verification.erreurs.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              </div>
            )
          ) : null}
        </div>
      </section>
    </>
  );
}
