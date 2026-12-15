// Fichiers produits par une tâche (ADR 0084) : chacun s'ouvre d'un clic. Le nom affiche un
// aperçu dans la page (texte, tableau CSV, image), « Ouvrir avec l'application » le lance sur
// la machine d'Estran, l'icône dossier le montre dans l'explorateur, l'icône flèche le
// télécharge. Un programme (.exe, .bat, .sh…) écrit par un agent demande confirmation avant
// d'être lancé. Seuls les fichiers écrits par la carte sont servis (ADR 0060).

import { useEffect, useState } from "react";
import { Button, Dialog, Heading, Modal, ModalOverlay } from "react-aria-components";
import { api, dateLisible } from "../api";
import type { FichierCarte } from "../api";
import { useDirect } from "../direct";
import { Icone } from "../icones/Icone";
import { MessageErreur } from "./Erreur";

export type FichierProduit = { chemin: string; operation: string; date: string | null };

/** Extensions lancées comme programmes par le système : confirmation avant ouverture. */
const EXECUTABLES = /\.(exe|msi|bat|cmd|com|scr|ps1|psm1|vbs|vbe|wsf|js|jse|hta|lnk|reg|sh|bash|command|app|jar|py|pyw|appimage|desktop)$/i;
const IMAGES = /\.(png|jpe?g|gif|webp)$/i;
/** Lignes d'un CSV montrées dans l'aperçu. */
const LIGNES_CSV = 50;

export function nomFichier(chemin: string): string {
  return chemin.split(/[\\/]/).pop() || chemin;
}

function dossierDe(chemin: string): string {
  const parties = chemin.split(/[\\/]/);
  return parties.length > 1 ? parties.slice(0, -1).join("/") : "";
}

export function estExecutable(chemin: string): boolean {
  return EXECUTABLES.test(chemin);
}

/** Découpe naïve d'un CSV (guillemets doubles gérés), séparateur virgule ou point-virgule. */
export function lireCsv(texte: string): string[][] {
  const premiere = texte.split("\n", 1)[0] ?? "";
  const separateur = (premiere.match(/;/g)?.length ?? 0) > (premiere.match(/,/g)?.length ?? 0) ? ";" : ",";
  const lignes: string[][] = [];
  let ligne: string[] = [];
  let champ = "";
  let entre = false;
  for (let i = 0; i < texte.length; i++) {
    const c = texte[i]!;
    if (entre) {
      if (c === '"' && texte[i + 1] === '"') {
        champ += '"';
        i++;
      } else if (c === '"') entre = false;
      else champ += c;
    } else if (c === '"') entre = true;
    else if (c === separateur) {
      ligne.push(champ);
      champ = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && texte[i + 1] === "\n") i++;
      ligne.push(champ);
      lignes.push(ligne);
      ligne = [];
      champ = "";
      if (lignes.length > LIGNES_CSV) break;
    } else champ += c;
  }
  if (champ || ligne.length) lignes.push([...ligne, champ]);
  return lignes;
}

export function ListeFichiers({
  agent,
  carte,
  fichiers,
}: {
  agent: string;
  carte: string;
  fichiers: FichierProduit[];
}) {
  const { annoncer } = useDirect();
  const [ouvert, setOuvert] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [aConfirmer, setAConfirmer] = useState<string | null>(null);

  function ouvrir(chemin: string, mode: "application" | "dossier") {
    setErreur(null);
    api
      .ouvrirFichierCarte(agent, carte, chemin, mode)
      .then(() =>
        annoncer(
          mode === "application"
            ? `« ${nomFichier(chemin)} » ouvert avec son application.`
            : `Dossier de « ${nomFichier(chemin)} » ouvert dans l'explorateur.`,
        ),
      )
      .catch((e: Error) => setErreur(e.message));
  }

  if (!fichiers.length) return null;
  return (
    <>
      <ul className="fichiers-produits">
        {fichiers.map((f) => {
          const nom = nomFichier(f.chemin);
          const dossier = dossierDe(f.chemin);
          const ecrit = f.operation === "ecrit";
          const idApercu = `apercu-${carte}-${f.chemin}`.replace(/[^A-Za-z0-9_-]/g, "-");
          return (
            <li key={f.chemin}>
              <div className="fichier-produit">
                <Icone nom="fichier" className="fichier-icone" />
                <span className="fichier-nom">
                  {ecrit ? (
                    <Button
                      className="bouton bouton-lien"
                      aria-expanded={ouvert === f.chemin}
                      aria-controls={ouvert === f.chemin ? idApercu : undefined}
                      onPress={() => setOuvert(ouvert === f.chemin ? null : f.chemin)}
                    >
                      {nom}
                      <span className="visuellement-cache"> : aperçu</span>
                    </Button>
                  ) : (
                    <span>{nom}</span>
                  )}
                  <span className="petit attenue">
                    {dossier ? `${dossier} · ` : ""}
                    {ecrit ? "écrit" : "supprimé"}
                    {f.date ? ` le ${dateLisible(f.date)}` : ""}
                  </span>
                </span>
                {ecrit ? (
                  <span className="fichier-actions">
                    <Button
                      className="bouton secondaire petit-bouton"
                      onPress={() => (estExecutable(f.chemin) ? setAConfirmer(f.chemin) : ouvrir(f.chemin, "application"))}
                    >
                      <Icone nom="ouvrir" />
                      Ouvrir avec l'application<span className="visuellement-cache"> : {nom}</span>
                    </Button>
                    <Button
                      className="bouton secondaire petit-bouton"
                      aria-label={`Afficher ${nom} dans son dossier`}
                      onPress={() => ouvrir(f.chemin, "dossier")}
                    >
                      <Icone nom="dossier" />
                    </Button>
                    <a
                      className="bouton secondaire petit-bouton"
                      href={api.fichierCarteBrut(agent, carte, f.chemin)}
                      download={nom}
                      aria-label={`Télécharger ${nom}`}
                    >
                      <Icone nom="telecharger" />
                    </a>
                  </span>
                ) : null}
              </div>
              {ouvert === f.chemin ? <Apercu id={idApercu} agent={agent} carte={carte} chemin={f.chemin} /> : null}
            </li>
          );
        })}
      </ul>
      {erreur ? <MessageErreur message={erreur} /> : null}
      <ModalOverlay
        className="voile"
        isOpen={aConfirmer !== null}
        onOpenChange={(o) => (!o ? setAConfirmer(null) : undefined)}
        isDismissable
      >
        <Modal className="fenetre">
          <Dialog role="alertdialog">
            {({ close }) => (
              <>
                <Heading slot="title">Lancer le programme « {nomFichier(aConfirmer ?? "")} » ?</Heading>
                <p>
                  Ce fichier a été écrit par un agent et s'exécutera sur cette machine avec vos droits. Ne le
                  lancez que si vous savez ce qu'il fait ; sinon, affichez-le dans son dossier ou téléchargez-le
                  pour le lire d'abord.
                </p>
                <div className="actions">
                  <Button className="bouton secondaire" onPress={close} autoFocus>
                    Ne pas lancer
                  </Button>
                  <Button
                    className="bouton danger"
                    onPress={() => {
                      if (aConfirmer) ouvrir(aConfirmer, "application");
                      close();
                    }}
                  >
                    Lancer le programme
                  </Button>
                </div>
              </>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </>
  );
}

function Apercu({ id, agent, carte, chemin }: { id: string; agent: string; carte: string; chemin: string }) {
  const image = IMAGES.test(chemin);
  const [fichier, setFichier] = useState<FichierCarte | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  useEffect(() => {
    if (image) return;
    let actif = true;
    api
      .fichierCarte(agent, carte, chemin)
      .then((f) => (actif ? setFichier(f) : undefined))
      .catch((e: Error) => (actif ? setErreur(e.message) : undefined));
    return () => {
      actif = false;
    };
  }, [agent, carte, chemin, image]);
  const nom = nomFichier(chemin);
  return (
    <section id={id} className="apercu-fichier" aria-label={`Aperçu de ${nom}`}>
      {image ? (
        <img src={api.fichierCarteBrut(agent, carte, chemin)} alt={`Aperçu de ${nom}`} className="apercu-image" />
      ) : erreur ? (
        <MessageErreur message={erreur} />
      ) : !fichier ? (
        <p>Chargement de l'aperçu…</p>
      ) : (
        <>
          <p className="petit attenue">
            {fichier.taille.toLocaleString("fr-FR")} octets
            {fichier.tronque ? ", début seulement" : ""}
          </p>
          {fichier.binaire ? (
            <p>Fichier binaire : pas d'aperçu. Ouvrez-le avec son application ou téléchargez-le.</p>
          ) : /\.(csv|tsv)$/i.test(chemin) ? (
            <TableauCsv lignes={lireCsv(fichier.contenu)} nom={nom} />
          ) : (
            <pre className="texte-preformate">{fichier.contenu}</pre>
          )}
        </>
      )}
    </section>
  );
}

function TableauCsv({ lignes, nom }: { lignes: string[][]; nom: string }) {
  const [entete, ...corps] = lignes;
  if (!entete) return <p>Fichier vide.</p>;
  return (
    <div className="defilement" tabIndex={0} role="region" aria-label={`Tableau de ${nom}`}>
      <table className="tableau">
        <caption className="visuellement-cache">Contenu de {nom}</caption>
        <thead>
          <tr>
            {entete.map((c, i) => (
              <th key={i} scope="col">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {corps.slice(0, LIGNES_CSV).map((l, i) => (
            <tr key={i}>
              {l.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {corps.length > LIGNES_CSV ? <p className="petit attenue">{LIGNES_CSV} premières lignes seulement.</p> : null}
    </div>
  );
}
