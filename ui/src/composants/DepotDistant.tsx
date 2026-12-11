// Dépôt distant du dépôt d'état (EF-VER-07, ADR 0041) : relier un dépôt GitHub privé ou un
// dossier (disque externe, NAS), choisir la fréquence d'envoi, envoyer maintenant, afficher
// la phrase de récupération de la clé de chiffrement. Le jeton part au coffre, jamais ailleurs.

import { useCallback, useEffect, useId, useState } from "react";
import { Button, Form, Label, Switch } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { EtatDepot } from "../api";
import { ChampTexte, Choix } from "./Champs";
import { useDirect } from "../direct";

const FREQUENCES = [
  { id: "apres_point", libelle: "Après chaque point de sauvegarde" },
  { id: "horaire", libelle: "Toutes les heures" },
  { id: "quotidienne", libelle: "Une fois par jour", aide: "Recommandé" },
  { id: "manuelle", libelle: "Seulement quand je le demande" },
];

export function DepotDistant() {
  const { annoncer } = useDirect();
  const idPhrase = useId();
  const [etat, setEtat] = useState<EtatDepot | null>(null);
  const [url, setUrl] = useState("");
  const [jeton, setJeton] = useState("");
  const [frequence, setFrequence] = useState("quotidienne");
  const [chiffrement, setChiffrement] = useState(true);
  const [enCours, setEnCours] = useState(false);
  const [retour, setRetour] = useState<{ texte: string; erreur: boolean } | null>(null);
  const [phrase, setPhrase] = useState<string | null>(null);
  const [modifier, setModifier] = useState(false);

  const charger = useCallback(() => {
    api
      .depot()
      .then((e) => {
        setEtat(e);
        if (e.frequence) setFrequence(e.frequence);
        if (e.chiffrement !== undefined) setChiffrement(e.chiffrement);
      })
      .catch((e: Error) => setRetour({ texte: e.message, erreur: true }));
  }, []);
  useEffect(charger, [charger]);

  async function executer(action: () => Promise<string>) {
    setEnCours(true);
    setRetour(null);
    try {
      const texte = await action();
      setRetour({ texte, erreur: false });
      annoncer(texte);
      charger();
    } catch (e) {
      setRetour({ texte: (e as Error).message, erreur: true });
    } finally {
      setEnCours(false);
    }
  }

  const relier = () =>
    executer(async () => {
      const r = await api.relierDepot({
        url: url.trim(),
        jeton: jeton.trim() || undefined,
        frequence,
        chiffrement,
      });
      setJeton("");
      setModifier(false);
      if (r.phrase) setPhrase(r.phrase);
      return `Dépôt relié${r.depot_github ? ` : ${r.depot_github}` : ""}.`;
    });

  if (etat === null) return <p>Chargement du dépôt distant…</p>;
  if (!etat.disponible) return <p>Le dépôt distant ne se règle pas depuis cette interface.</p>;

  const formulaire = !etat.relie || modifier;
  return (
    <>
      {etat.relie && !modifier ? (
        <dl className="details">
          <dt>Dépôt</dt>
          <dd>
            <code>{etat.url}</code>
          </dd>
          <dt>Envoi</dt>
          <dd>{etat.frequence_libelle}</dd>
          <dt>Chiffrement</dt>
          <dd>
            {etat.chiffrement
              ? `Mémoire, bible et archives chiffrées avant l'envoi${etat.cle ? ` (clé ${etat.cle})` : ""}`
              : "Désactivé : tout est envoyé en clair"}
          </dd>
          <dt>Dernier envoi</dt>
          <dd>{etat.derniere ? dateLisible(etat.derniere) : "Jamais"}</dd>
          {etat.derniere_erreur ? (
            <>
              <dt>Dernière erreur</dt>
              <dd className="texte-erreur">{etat.derniere_erreur}</dd>
            </>
          ) : null}
        </dl>
      ) : null}

      {formulaire ? (
        <Form
          className="grille-12 formulaire-depot"
          onSubmit={(e) => {
            e.preventDefault();
            void relier();
          }}
        >
          <div className="col-12">
            <ChampTexte
              label="Adresse du dépôt"
              valeur={url}
              onChange={setUrl}
              requis
              aide="Dépôt GitHub privé (https://github.com/compte/etat-estran) ou dossier d'un disque externe ou d'un NAS. Un dépôt public est refusé."
            />
          </div>
          <div className="col-8">
            <ChampTexte
              label="Jeton d'accès GitHub"
              valeur={jeton}
              onChange={setJeton}
              secret
              aide={
                etat.jeton_present
                  ? "Un jeton est déjà rangé dans le coffre : laissez vide pour le garder."
                  : "Jeton à grain fin limité à ce seul dépôt, droit « Contents : Read and write ». Inutile pour un dossier."
              }
            />
          </div>
          <div className="col-12">
            <Choix label="Fréquence d'envoi" options={FREQUENCES} valeur={frequence} onChange={setFrequence} />
          </div>
          <div className="col-12">
            <Switch className="interrupteur" isSelected={chiffrement} onChange={setChiffrement}>
              <span className="interrupteur-piste" aria-hidden="true">
                <span className="interrupteur-curseur" />
              </span>
              <Label elementType="span">Chiffrer la mémoire, la bible et les archives avant l'envoi</Label>
            </Switch>
          </div>
          <div className="col-12 barre-outils">
            <Button type="submit" className="bouton" isDisabled={enCours}>
              {enCours ? "Vérification…" : "Vérifier et relier"}
            </Button>
            {modifier ? (
              <Button className="bouton secondaire" onPress={() => setModifier(false)}>
                Annuler
              </Button>
            ) : null}
          </div>
        </Form>
      ) : (
        <div className="barre-outils">
          <Button
            className="bouton"
            isDisabled={enCours}
            onPress={() =>
              void executer(async () => {
                const r = await api.synchroniserDepot();
                return r.deja_a_jour
                  ? "Le dépôt distant est déjà à jour."
                  : `Envoyé : ${r.references} référence(s), ${r.objets_lfs} objet(s) volumineux.`;
              })
            }
          >
            {enCours ? "Envoi…" : "Envoyer maintenant"}
          </Button>
          <Button
            className="bouton secondaire"
            onPress={() => {
              setUrl(etat.url ?? "");
              setModifier(true);
            }}
          >
            Modifier
          </Button>
          {etat.chiffrement && etat.cle ? (
            <Button
              className="bouton secondaire"
              onPress={() =>
                void executer(async () => {
                  const r = await api.phraseRecuperation();
                  setPhrase(r.phrase);
                  return "Phrase de récupération affichée.";
                })
              }
            >
              Afficher la phrase de récupération
            </Button>
          ) : null}
          <Button
            className="bouton secondaire"
            onPress={() => void executer(async () => (await api.delierDepot(), "Dépôt distant oublié."))}
          >
            Ne plus envoyer
          </Button>
        </div>
      )}

      {phrase ? (
        <div className="carte-surface" role="region" aria-labelledby={idPhrase}>
          <h3 id={idPhrase}>Phrase de récupération</h3>
          <p>
            Notez-la hors de cette machine (papier, gestionnaire de mots de passe). Sans elle, l'état
            envoyé ne peut pas être restauré sur une autre machine.
          </p>
          <p>
            <code className="phrase">{phrase}</code>
          </p>
          <div className="barre-outils">
            <Button
              className="bouton secondaire"
              onPress={() => {
                void navigator.clipboard?.writeText(phrase);
                annoncer("Phrase copiée.");
              }}
            >
              Copier
            </Button>
            <Button className="bouton secondaire" onPress={() => setPhrase(null)}>
              Masquer
            </Button>
          </div>
        </div>
      ) : null}

      {retour ? (
        <p className={`message ${retour.erreur ? "erreur" : "succes"}`} role="status">
          {retour.texte}
        </p>
      ) : null}
      <p className="attenue petit">Secrets rangés dans : {etat.coffre}.</p>
    </>
  );
}
