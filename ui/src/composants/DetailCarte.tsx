// Détail d'une carte (ADR 0060) : tout ce qu'elle a produit, dans une fenêtre large à
// onglets. Résultat, tentatives et validations (avec l'historique des tours), fichiers
// écrits (contenu consultable), notifications, approbations, délégations et sous-agents.

import { useEffect, useState } from "react";
import {
  Button,
  Dialog,
  DialogTrigger,
  Heading,
  Modal,
  ModalOverlay,
  Tab,
  TabList,
  TabPanel,
  Tabs,
} from "react-aria-components";
import { api, dateLisible, montant } from "../api";
import type { DetailCarte as Detail, FichierCarte, RecuBoucle } from "../api";
import { MessageErreur } from "./Erreur";
import { STATUTS, Tours } from "./Recus";

const REPONSES: Record<string, string> = {
  approuvee: "Approuvée",
  refusee: "Refusée",
  modifiee: "Refusée avec une consigne",
  expiree: "Expirée (vaut refus)",
};

const STATUTS_ACTION: Record<string, string> = {
  faite: "faite",
  echouee: "échouée",
  prevue: "prévue",
  en_cours: "en cours",
  inconnue: "état inconnu",
};

function texte(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  return JSON.stringify(v);
}

function resumeDecision(d: Record<string, unknown>): string {
  for (const cle of ["enonce", "titre", "contenu", "decision"]) {
    const v = d[cle];
    if (typeof v === "string") return v;
  }
  return JSON.stringify(d);
}

function Resultat({ boucles }: { boucles: RecuBoucle[] }) {
  const derniere = boucles.find((b) => b.recu?.resultat);
  if (!derniere?.recu?.resultat) {
    return <p>Aucun résultat livré pour l'instant : aucune boucle n'a encore conclu cette carte.</p>;
  }
  return (
    <>
      <p className="petit attenue">
        Livré par la boucle du {dateLisible(derniere.debut)} ({STATUTS[derniere.statut] ?? derniere.statut}).
      </p>
      <p className="texte-preserve resultat-complet">{derniere.recu.resultat}</p>
    </>
  );
}

function Tentatives({ boucles }: { boucles: RecuBoucle[] }) {
  if (!boucles.length) return <p>Aucune boucle n'a encore traité cette carte.</p>;
  // Les boucles arrivent de la plus récente à la plus ancienne : on numérote dans l'ordre.
  const total = boucles.length;
  return (
    <ol className="liste-simple" reversed>
      {boucles.map((b, i) => {
        const r = b.recu;
        const verdict = r?.verdict;
        return (
          <li key={b.boucle}>
            <h3 className="titre-tentative">
              Tentative {total - i} : {STATUTS[b.statut] ?? b.statut}
              {r?.niveau ? `, niveau ${r.niveau}` : ""}
            </h3>
            <p className="petit attenue">Commencée le {dateLisible(b.debut)}</p>
            {r ? (
              <dl className="details petit">
                <div>
                  <dt>Validation</dt>
                  <dd>
                    {verdict
                      ? `${verdict.valide ? "acceptée" : "refusée"} (score ${verdict.score.toFixed(2)})`
                      : "pas de verdict"}
                  </dd>
                </div>
                <div>
                  <dt>Motif</dt>
                  <dd>{verdict?.motif || r.motif || "—"}</dd>
                </div>
                <div>
                  <dt>Modèles</dt>
                  <dd>{r.modeles?.join(", ") || "—"}</dd>
                </div>
                <div>
                  <dt>Durée</dt>
                  <dd>{r.duree_s === undefined ? "—" : `${Math.round(r.duree_s)} s, ${r.tours ?? 0} tours`}</dd>
                </div>
                <div>
                  <dt>Coût</dt>
                  <dd>{r.cout === undefined ? "—" : `${montant(r.cout)} $`}</dd>
                </div>
                <div>
                  <dt>Décisions</dt>
                  <dd>{r.decisions?.length ? r.decisions.map(resumeDecision).join(" ; ") : "Aucune"}</dd>
                </div>
                <div>
                  <dt>Sources citées</dt>
                  <dd>{r.sources?.length ? r.sources.join(", ") : "Aucune"}</dd>
                </div>
                <div>
                  <dt>Tokens</dt>
                  <dd>
                    {(r.tokens_entree ?? 0).toLocaleString("fr-FR")} en entrée,{" "}
                    {(r.tokens_sortie ?? 0).toLocaleString("fr-FR")} en sortie
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="petit attenue">Boucle pas encore close.</p>
            )}
            {b.tours ? <Tours tours={b.tours} /> : null}
          </li>
        );
      })}
    </ol>
  );
}

function Fichiers({ agent, detail }: { agent: string; detail: Detail }) {
  const [ouvert, setOuvert] = useState<FichierCarte | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  if (!detail.fichiers.length) return <p>Cette carte n'a écrit aucun fichier.</p>;
  function lire(chemin: string) {
    setErreur(null);
    api
      .fichierCarte(agent, detail.carte.id, chemin)
      .then(setOuvert)
      .catch((e: Error) => {
        setOuvert(null);
        setErreur(e.message);
      });
  }
  return (
    <>
      <ul className="liste-simple">
        {detail.fichiers.map((f) => (
          <li key={f.chemin}>
            <code>{f.chemin}</code>{" "}
            <span className="petit attenue">
              {f.operation === "ecrit" ? "écrit" : "supprimé"} le {dateLisible(f.date)}
            </span>{" "}
            {f.operation === "ecrit" ? (
              <Button className="bouton secondaire petit-bouton" onPress={() => lire(f.chemin)}>
                Afficher<span className="visuellement-cache"> {f.chemin}</span>
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
      {erreur ? <MessageErreur message={erreur} /> : null}
      {ouvert ? (
        <section className="apercu-fichier" aria-label={`Contenu de ${ouvert.chemin}`}>
          <p className="petit attenue">
            {ouvert.chemin} : {ouvert.taille.toLocaleString("fr-FR")} octets
            {ouvert.tronque ? ", début seulement" : ""}
          </p>
          {ouvert.binaire ? (
            <p>Fichier binaire : contenu non affiché.</p>
          ) : (
            <pre className="texte-preformate">{ouvert.contenu}</pre>
          )}
        </section>
      ) : null}
    </>
  );
}

function Notifications({ detail }: { detail: Detail }) {
  if (!detail.notifications.length) return <p>Aucune notification envoyée pour cette carte.</p>;
  return (
    <ul className="liste-simple">
      {detail.notifications.map((n, i) => (
        <li key={i}>
          <p className="petit attenue">
            {dateLisible(n.date)} · {STATUTS_ACTION[n.statut] ?? n.statut}
          </p>
          <p className="texte-preserve">{n.texte}</p>
        </li>
      ))}
    </ul>
  );
}

function Approbations({ detail }: { detail: Detail }) {
  if (!detail.approbations.length) return <p>Aucune demande d'approbation pour cette carte.</p>;
  return (
    <ul className="liste-simple">
      {detail.approbations.map((d) => (
        <li key={d.id}>
          <h3 className="titre-tentative">
            {d.outil ? `Action « ${d.outil} »` : d.nature} :{" "}
            {d.reponse ? (REPONSES[d.reponse] ?? d.reponse) : "en attente de votre réponse"}
          </h3>
          <dl className="details petit">
            <div>
              <dt>Demandée le</dt>
              <dd>{dateLisible(d.cree_le)}</dd>
            </div>
            <div>
              <dt>Raison</dt>
              <dd>{d.raison || "—"}</dd>
            </div>
            {d.parametres && Object.keys(d.parametres).length ? (
              <div>
                <dt>Paramètres</dt>
                <dd>
                  {Object.entries(d.parametres).map(([cle, v]) => (
                    <span key={cle} className="texte-preserve">
                      {cle} : {texte(v)}
                      <br />
                    </span>
                  ))}
                </dd>
              </div>
            ) : null}
            {d.consequences ? (
              <div>
                <dt>Conséquences</dt>
                <dd>{d.consequences}</dd>
              </div>
            ) : null}
            {d.reponse ? (
              <div>
                <dt>Réponse</dt>
                <dd>
                  {dateLisible(d.repondu_le)}
                  {d.canal ? ` par ${d.canal}` : ""}
                  {d.commentaire ? ` : ${d.commentaire}` : ""}
                </dd>
              </div>
            ) : null}
          </dl>
        </li>
      ))}
    </ul>
  );
}

function Delegations({ detail }: { detail: Detail }) {
  const delegations = detail.boucles.flatMap((b) => b.recu?.delegations ?? []);
  const sousAgents = detail.boucles.flatMap((b) => b.recu?.sous_agents ?? []);
  const lancements = detail.actions.filter((a) => a.outil === "sous_agent");
  if (!delegations.length && !sousAgents.length && !lancements.length) {
    return <p>Cette carte n'a rien délégué à un autre agent ni lancé de sous-agent.</p>;
  }
  return (
    <>
      {delegations.length ? (
        <>
          <h3 className="titre-tentative">Délégations</h3>
          <ul className="liste-simple">
            {delegations.map((d, i) => (
              <li key={i}>
                {texte(d.role) === "envoyee" ? "Envoyée à " : "Réponse de "}
                <strong>{texte(d.destinataire)}</strong> : {texte(d.titre)} ({texte(d.etat)}
                {typeof d.cout === "number" ? `, ${montant(d.cout)} $` : ""})
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {sousAgents.length || lancements.length ? (
        <>
          <h3 className="titre-tentative">Sous-agents</h3>
          <ul className="liste-simple">
            {sousAgents.map((s, i) => (
              <li key={`s${i}`}>
                Mission {texte(s.mission)} : {texte(s.statut)}, {texte(s.tours)} tours
                {typeof s.cout === "number" ? `, ${montant(s.cout)} $` : ""}
                {s.motif ? ` (${texte(s.motif)})` : ""}
              </li>
            ))}
            {lancements.map((a, i) => (
              <li key={`l${i}`}>
                <p className="petit attenue">Résultat rendu le {dateLisible(a.date)}</p>
                <p className="texte-preserve">{a.resultat || "—"}</p>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </>
  );
}

function Contenu({ agent, carte }: { agent: string; carte: string }) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  useEffect(() => {
    api
      .detailCarte(agent, carte)
      .then(setDetail)
      .catch((e: Error) => setErreur(e.message));
  }, [agent, carte]);
  if (erreur) return <MessageErreur message={erreur} />;
  if (!detail) return <p>Chargement du détail…</p>;
  const onglets: [string, string, number | null][] = [
    ["resultat", "Résultat", null],
    ["tentatives", "Tentatives et validations", detail.boucles.length],
    ["fichiers", "Fichiers", detail.fichiers.length],
    ["notifications", "Notifications", detail.notifications.length],
    ["approbations", "Approbations", detail.approbations.length],
    ["delegations", "Délégations", null],
  ];
  return (
    <Tabs className="onglets">
      <TabList aria-label="Parties du détail" className="liste-onglets">
        {onglets.map(([id, libelle, nombre]) => (
          <Tab key={id} id={id} className="onglet">
            {libelle}
            {nombre !== null ? ` (${nombre})` : ""}
          </Tab>
        ))}
      </TabList>
      <TabPanel id="resultat" className="panneau-onglet">
        <Resultat boucles={detail.boucles} />
      </TabPanel>
      <TabPanel id="tentatives" className="panneau-onglet">
        <Tentatives boucles={detail.boucles} />
      </TabPanel>
      <TabPanel id="fichiers" className="panneau-onglet">
        <Fichiers agent={agent} detail={detail} />
      </TabPanel>
      <TabPanel id="notifications" className="panneau-onglet">
        <Notifications detail={detail} />
      </TabPanel>
      <TabPanel id="approbations" className="panneau-onglet">
        <Approbations detail={detail} />
      </TabPanel>
      <TabPanel id="delegations" className="panneau-onglet">
        <Delegations detail={detail} />
      </TabPanel>
    </Tabs>
  );
}

export function BoutonDetail({ agent, carte, titre }: { agent: string; carte: string; titre: string }) {
  return (
    <DialogTrigger>
      <Button className="bouton secondaire petit-bouton">
        Détail<span className="visuellement-cache"> de « {titre} »</span>
      </Button>
      <ModalOverlay className="voile" isDismissable>
        <Modal className="fenetre fenetre-large">
          <Dialog>
            {({ close }) => (
              <>
                <Heading slot="title">Détail de « {titre} »</Heading>
                <Contenu agent={agent} carte={carte} />
                <div className="actions">
                  <Button className="bouton" onPress={close} autoFocus>
                    Fermer
                  </Button>
                </div>
              </>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </DialogTrigger>
  );
}
