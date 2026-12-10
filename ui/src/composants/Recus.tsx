// Reçu d'une carte terminée (EF-TDB-06) : modèles, durée, coût, actions, décisions et sources
// de chacune de ses boucles, dans une fenêtre modale ; chaque boucle ouvre sa trace.

import { useEffect, useState } from "react";
import { Button, Dialog, DialogTrigger, Heading, Modal, ModalOverlay } from "react-aria-components";
import { api, dateLisible, montant } from "../api";
import type { RecuBoucle } from "../api";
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
