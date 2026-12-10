// Points de sauvegarde : liste (date, nom, agent, carte, résumé), création d'un point nommé en
// un clic et comparaison de deux points (EF-SAV-03, EF-SAV-04). La restauration reste dans la
// ligne de commande (« estran sauvegarde restaurer ») : elle exige les agents arrêtés.
// La section « Dépôt distant » relie le dépôt d'état à GitHub ou à un dossier (EF-VER-07).
// « Dernier point non créé » montre un échec (souvent un secret probable) tant qu'aucun point
// n'a réussi depuis, et permet de lever un faux positif par son empreinte (ADR 0057).

import { useCallback, useEffect, useState } from "react";
import { Button, Form } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { EchecSauvegarde, PointSauvegarde } from "../api";
import { ChampTexte, Liste } from "../composants/Champs";
import { DepotDistant } from "../composants/DepotDistant";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

const LIBELLES_DECLENCHEUR: Record<string, string> = {
  manuel: "Manuel",
  interface: "Manuel (interface)",
  fin_de_carte: "Fin de carte",
  periodique: "Périodique",
  configuration: "Configuration modifiée",
  avant_migration: "Avant migration",
  avant_restauration: "Avant restauration",
  restauration: "Restauration",
  migration: "Migration depuis une autre machine",
  export: "Export",
};
const LIBELLES_CHANGEMENT: Record<string, string> = {
  ajout: "Ajouté",
  modification: "Modifié",
  suppression: "Supprimé",
};

export function PageSauvegardes() {
  const { annoncer } = useDirect();
  const [points, setPoints] = useState<PointSauvegarde[] | null>(null);
  const [disponible, setDisponible] = useState(true);
  const [erreur, setErreur] = useState<string | null>(null);
  const [nom, setNom] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [retour, setRetour] = useState<{ texte: string; erreur: boolean } | null>(null);
  const [avant, setAvant] = useState("");
  const [apres, setApres] = useState("");
  const [changements, setChangements] = useState<{ type: string; chemin: string }[] | null>(null);
  const [echec, setEchec] = useState<EchecSauvegarde | null>(null);

  const charger = useCallback(() => {
    api
      .sauvegardes()
      .then((r) => {
        setPoints(r.points);
        setDisponible(r.disponible);
        setEchec(r.echec ?? null);
        setErreur(null);
        const etiquettes = r.points.map((p) => p.etiquette ?? "").filter(Boolean);
        setApres((v) => v || etiquettes[0] || "");
        setAvant((v) => v || etiquettes[1] || etiquettes[0] || "");
      })
      .catch((e: Error) => setErreur(e.message));
  }, []);

  useEffect(charger, [charger]);

  async function creer() {
    setEnCours(true);
    setRetour(null);
    try {
      const r = await api.creerPoint(nom.trim());
      const texte = `Point « ${nom.trim()} » créé (${r.resume.split("\n")[0] || "aucun changement"}).`;
      setRetour({ texte, erreur: false });
      annoncer(texte);
      setNom("");
      charger();
    } catch (e) {
      setRetour({ texte: (e as Error).message, erreur: true });
    } finally {
      setEnCours(false);
    }
  }

  async function reessayer(autoriser: boolean) {
    if (!echec) return;
    setEnCours(true);
    setRetour(null);
    try {
      if (autoriser) {
        const empreintes = [...new Set(echec.detections.map((d) => d.empreinte))];
        await api.autoriserEmpreintes(empreintes, `faux positif (${echec.nom})`);
      }
      const r = await api.creerPoint(echec.nom);
      const texte = `Point « ${echec.nom} » créé (${r.resume.split("\n")[0] || "aucun changement"}).`;
      setRetour({ texte, erreur: false });
      annoncer(texte);
    } catch (e) {
      setRetour({ texte: (e as Error).message, erreur: true });
    } finally {
      setEnCours(false);
      charger();
    }
  }

  async function comparer() {
    setChangements(null);
    try {
      const r = await api.comparerPoints(avant, apres);
      setChangements(r.changements);
      annoncer(`${r.changements.length} fichiers diffèrent entre les deux points.`);
    } catch (e) {
      setRetour({ texte: (e as Error).message, erreur: true });
    }
  }

  const options = (points ?? [])
    .filter((p) => p.etiquette)
    .map((p) => ({ id: p.etiquette as string, libelle: `${p.nom} · ${dateLisible(p.cree_le)}` }));

  return (
    <>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {!disponible ? (
        <p>Les points de sauvegarde ne sont pas disponibles depuis cette interface.</p>
      ) : (
        <>
          {echec ? (
            <EchecPoint echec={echec} enCours={enCours} onReessayer={(a) => void reessayer(a)} />
          ) : null}
          <section aria-labelledby="titre-nouveau-point">
            <h2 id="titre-nouveau-point">Nouveau point</h2>
            <Form
              className="formulaire-message"
              onSubmit={(e) => {
                e.preventDefault();
                void creer();
              }}
            >
              <ChampTexte
                label="Nom du point"
                valeur={nom}
                onChange={setNom}
                aide="Par exemple « Avant essai du nouveau modèle ». Les secrets ne sont jamais exportés."
                requis
              />
              <Button type="submit" className="bouton" isDisabled={enCours}>
                {enCours ? "Création…" : "Créer le point"}
              </Button>
            </Form>
            {retour ? (
              <p className={`message ${retour.erreur ? "erreur" : "succes"}`} role="status">
                {retour.texte}
              </p>
            ) : null}
          </section>

          <section aria-labelledby="titre-liste-points">
            <h2 id="titre-liste-points">Points existants</h2>
            {points === null ? (
              <p>Chargement des points…</p>
            ) : points.length === 0 ? (
              <p>Aucun point de sauvegarde pour l'instant.</p>
            ) : (
              <div className="defilement" tabIndex={0} role="region" aria-labelledby="legende-points">
                <table className="tableau">
                  <caption id="legende-points">
                    {points.length} point{points.length > 1 ? "s" : ""}, du plus récent au plus ancien
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Date</th>
                      <th scope="col">Nom</th>
                      <th scope="col">Origine</th>
                      <th scope="col">Agent</th>
                      <th scope="col">Carte</th>
                      <th scope="col">Changements</th>
                    </tr>
                  </thead>
                  <tbody>
                    {points.map((p) => (
                      <tr key={p.id}>
                        <td>{dateLisible(p.cree_le)}</td>
                        <td>{p.nom}</td>
                        <td>{LIBELLES_DECLENCHEUR[p.declencheur] ?? p.declencheur}</td>
                        <td>{p.agent ?? "—"}</td>
                        <td>{p.carte ? <code>{p.carte}</code> : "—"}</td>
                        <td className="details-span">{p.resume.split("\n")[0] || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section aria-labelledby="titre-depot-distant">
            <h2 id="titre-depot-distant">Dépôt distant</h2>
            <DepotDistant />
          </section>

          {options.length >= 2 ? (
            <section aria-labelledby="titre-comparer">
              <h2 id="titre-comparer">Comparer deux points</h2>
              <div className="barre-outils">
                <Liste label="Point de départ" options={options} valeur={avant} onChange={setAvant} />
                <Liste label="Point d'arrivée" options={options} valeur={apres} onChange={setApres} />
                <Button className="bouton" onPress={() => void comparer()}>
                  Comparer
                </Button>
              </div>
              {changements === null ? null : changements.length === 0 ? (
                <p>Aucune différence entre ces deux points.</p>
              ) : (
                <ul aria-label="Fichiers qui diffèrent">
                  {changements.map((c) => (
                    <li key={c.chemin}>
                      {LIBELLES_CHANGEMENT[c.type] ?? c.type} : <code>{c.chemin}</code>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ) : null}
        </>
      )}
    </>
  );
}

function EchecPoint({
  echec,
  enCours,
  onReessayer,
}: {
  echec: EchecSauvegarde;
  enCours: boolean;
  onReessayer: (autoriser: boolean) => void;
}) {
  const empreintes = new Set(echec.detections.map((d) => d.empreinte));
  const origine = LIBELLES_DECLENCHEUR[echec.declencheur] ?? echec.declencheur;
  return (
    <section aria-labelledby="titre-echec-point" className="carte-surface">
      <h2 id="titre-echec-point">Dernier point non créé</h2>
      <p className="message erreur">
        Le point « {echec.nom} » ({origine}, {dateLisible(echec.date)}) n'a pas été créé : {echec.erreur}{" "}
        Aucun point n'a réussi depuis : vos données ne sont plus sauvegardées tant que la cause
        reste là.
      </p>
      {echec.detections.length > 0 ? (
        <>
          <p>
            Le contenu signalé n'est jamais affiché ni écrit, seule son empreinte l'est. Ouvrez le
            fichier indiqué pour juger : un identifiant ou une sortie de modèle est un faux
            positif ; une vraie clé doit être retirée des données (et changée chez le
            fournisseur).
          </p>
          <div className="defilement" tabIndex={0} role="region" aria-labelledby="legende-detections">
            <table className="tableau">
              <caption id="legende-detections">
                {echec.detections_total} secret{echec.detections_total > 1 ? "s" : ""} probable
                {echec.detections_total > 1 ? "s" : ""}, {empreintes.size} empreinte
                {empreintes.size > 1 ? "s" : ""} distincte{empreintes.size > 1 ? "s" : ""}
                {echec.detections_total > echec.detections.length
                  ? ` (${echec.detections.length} premiers affichés)`
                  : ""}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Fichier</th>
                  <th scope="col">Ligne</th>
                  <th scope="col">Règle</th>
                  <th scope="col">Empreinte</th>
                </tr>
              </thead>
              <tbody>
                {echec.detections.map((d, i) => (
                  <tr key={`${d.chemin}-${d.ligne}-${d.empreinte}-${i}`}>
                    <td>
                      <code>{d.chemin}</code>
                    </td>
                    <td>{d.ligne}</td>
                    <td>{d.regle}</td>
                    <td>
                      <code>{d.empreinte.slice(0, 16)}…</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
      <div className="barre-outils">
        {empreintes.size > 0 ? (
          <Button className="bouton" isDisabled={enCours} onPress={() => onReessayer(true)}>
            {`Faux positifs : autoriser ${empreintes.size} empreinte${empreintes.size > 1 ? "s" : ""} et réessayer`}
          </Button>
        ) : null}
        <Button className="bouton secondaire" isDisabled={enCours} onPress={() => onReessayer(false)}>
          Réessayer sans rien autoriser
        </Button>
      </div>
    </section>
  );
}
