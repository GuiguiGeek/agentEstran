// Reçu d'une carte (EF-TDB-06) : livrable, modèles, durée, coût, actions, décisions et sources
// de chacune de ses boucles, dans une fenêtre modale ; chaque boucle ouvre sa trace.

import { useEffect, useState } from "react";
import { Button, Dialog, DialogTrigger, Heading, Modal, ModalOverlay } from "react-aria-components";
import { api, dateLisible, montant } from "../api";
import type { MessageTour, RecuBoucle } from "../api";
import { MessageErreur } from "./Erreur";

const STATUTS: Record<string, string> = {
  terminee: "Terminée",
  echouee: "Échouée",
  suspendue: "Suspendue",
  interrompue: "Interrompue",
  abandonnee: "Abandonnée",
  en_cours: "En cours",
};

function resumeAction(a: Record<string, unknown>): string {
  const outil = typeof a.outil === "string" ? a.outil : "action";
  const statut = typeof a.statut === "string" ? ` (${a.statut})` : "";
  return `${outil}${statut}`;
}

function resumeDecision(d: Record<string, unknown>): string {
  for (const cle of ["enonce", "titre", "contenu", "decision"]) {
    const v = d[cle];
    if (typeof v === "string") return v;
  }
  return JSON.stringify(d);
}

const ROLES: Record<string, string> = {
  assistant: "Modèle",
  tool: "Résultat d'outil",
  user: "Consigne",
  system: "Système",
};

function texteAppel(a: MessageTour["appels_outils"][number]): string {
  const args = a.arguments === undefined ? "" : ` ${JSON.stringify(a.arguments)}`;
  return `${a.nom ?? "outil"}${args}`;
}

function Tours({ tours }: { tours: NonNullable<RecuBoucle["tours"]> }) {
  if (!tours.length) return null;
  return (
    <details className="tours">
      <summary>Historique des tours ({tours.length})</summary>
      <ol className="liste-simple">
        {tours.map((t) => (
          <li key={t.rang}>
            <p className="petit">
              <strong>Tour {t.rang}</strong>
            </p>
            {t.messages.map((m, i) => (
              <div key={i} className="message-tour">
                <p className="petit attenue">{ROLES[m.role] ?? m.role}</p>
                {m.contenu ? <p className="texte-preserve">{m.contenu}</p> : null}
                {m.appels_outils.length ? (
                  <ul className="petit">
                    {m.appels_outils.map((a, j) => (
                      <li key={j}>
                        Appel : <code>{texteAppel(a)}</code>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ))}
          </li>
        ))}
      </ol>
    </details>
  );
}

function Contenu({ agent, carte }: { agent: string; carte: string }) {
  const [recus, setRecus] = useState<RecuBoucle[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  useEffect(() => {
    api
      .recus(agent, carte)
      .then((r) => setRecus(r.recus))
      .catch((e: Error) => setErreur(e.message));
  }, [agent, carte]);
  if (erreur) return <MessageErreur message={erreur} />;
  if (!recus) return <p>Chargement du reçu…</p>;
  if (!recus.length) return <p>Aucune boucle n'a encore traité cette carte.</p>;
  return (
    <ol className="liste-simple">
      {recus.map((b) => {
        const r = b.recu;
        return (
          <li key={b.boucle}>
            <p>
              <strong>Boucle du {dateLisible(b.debut)}</strong> : {STATUTS[b.statut] ?? b.statut}
            </p>
            {r?.resultat ? (
              <div className="livrable">
                <p>
                  <strong>Résultat livré</strong>
                </p>
                <p className="texte-preserve">{r.resultat}</p>
              </div>
            ) : null}
            {r ? (
              <dl className="details petit">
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
                  <dt>Tokens</dt>
                  <dd>
                    {(r.tokens_entree ?? 0).toLocaleString("fr-FR")} en entrée, {(r.tokens_sortie ?? 0).toLocaleString("fr-FR")} en sortie
                  </dd>
                </div>
                <div>
                  <dt>Actions</dt>
                  <dd>{r.actions?.length ? r.actions.map(resumeAction).join(", ") : "Aucune"}</dd>
                </div>
                <div>
                  <dt>Décisions</dt>
                  <dd>{r.decisions?.length ? r.decisions.map(resumeDecision).join(" ; ") : "Aucune"}</dd>
                </div>
                <div>
                  <dt>Sources citées</dt>
                  <dd>{r.sources?.length ? r.sources.join(", ") : "Aucune"}</dd>
                </div>
                {r.motif ? (
                  <div>
                    <dt>Motif</dt>
                    <dd>{r.motif}</dd>
                  </div>
                ) : null}
              </dl>
            ) : (
              <p className="petit attenue">Pas de reçu : la boucle n'est pas close.</p>
            )}
            {b.tours ? <Tours tours={b.tours} /> : null}
          </li>
        );
      })}
    </ol>
  );
}

export function BoutonRecu({ agent, carte, titre }: { agent: string; carte: string; titre: string }) {
  return (
    <DialogTrigger>
      <Button className="bouton secondaire petit-bouton">
        Reçu<span className="visuellement-cache"> de « {titre} »</span>
      </Button>
      <ModalOverlay className="voile" isDismissable>
        <Modal className="fenetre">
          <Dialog>
            {({ close }) => (
              <>
                <Heading slot="title">Reçu de « {titre} »</Heading>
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
