// Barre latérale (ADR 0064, 0078, 0083) : l'équipage (ce que fait chaque agent), les
// conversations récentes, pour y revenir en un clic, et la dépense du mois face au plafond de
// budgets.yaml. Relue à chaque changement du kanban et, au plus toutes les 5 s, du journal.

import { useCallback, useEffect, useState } from "react";
import { Button, Link } from "react-aria-components";
import { api, apiConversations, LIBELLES_ETATS_AGENT, montant } from "../api";
import type { EtatAgent, Equipier, Menu, ResumeConversation } from "../api";
import { useDirect } from "../direct";
import { Icone } from "../icones/Icone";
import type { NomIcone } from "../icones/Icone";
import { etatConversation } from "../pages/Accueil";
import { AvecBulle } from "./Coquille";
import { Jauge } from "./Jauges";

export function useMenu(): Menu | null {
  const { ecouter } = useDirect();
  const [menu, setMenu] = useState<Menu | null>(null);
  const lire = useCallback(() => {
    api
      .menu()
      .then(setMenu)
      .catch(() => setMenu(null));
  }, []);
  useEffect(() => {
    lire();
    const minuterie = window.setInterval(lire, 60_000);
    return () => window.clearInterval(minuterie);
  }, [lire]);
  // Les actions des agents arrivent par le journal : relecture au plus toutes les 5 s.
  useEffect(() => {
    let attente: number | null = null;
    const bientot = () => {
      if (attente === null) attente = window.setTimeout(() => ((attente = null), lire()), 5_000);
    };
    const arreter = ecouter({ kanban: lire, journal: bientot });
    return () => {
      arreter();
      if (attente !== null) window.clearTimeout(attente);
    };
  }, [ecouter, lire]);
  return menu;
}

/** Présentation de chaque état d'un équipier : icône marine (ADR 0081) et libellé. */
export const ETATS_EQUIPAGE: Record<Equipier["etat"], { icone: NomIcone; libelle: string }> = {
  attend: { icone: "pavillon", libelle: "Attend votre accord" },
  travaille: { icone: "vague", libelle: "Au travail" },
  controle: { icone: "loupe", libelle: "Contrôle du résultat" },
  bloque: { icone: "rocher", libelle: "Bloqué" },
  repos: { icone: "lune", libelle: "Au repos" },
};

/** Processus d'agent à l'arrêt : leur état prime sur « Au repos ». */
const PROCESSUS_ARRETES = new Set(["suspendu", "arret", "arrete", "inconnu"]);

/** Où mène un équipier : la conversation de sa carte, sinon son kanban. */
export function lienEquipier(e: Equipier): string {
  const agent = encodeURIComponent(e.agent);
  return e.carte?.conversation
    ? `#/conversation/de-carte/${agent}/${encodeURIComponent(e.carte.id)}`
    : `#/kanban/${agent}`;
}

/** Ligne d'état d'un équipier, avec l'état du processus quand il est arrêté ou suspendu. */
export function texteEquipier(e: Equipier, processus?: EtatAgent): string {
  if (processus && PROCESSUS_ARRETES.has(processus.etat)) {
    const libelle = LIBELLES_ETATS_AGENT[processus.etat] ?? processus.etat;
    return e.actives ? `${libelle} · ${e.action}` : libelle;
  }
  return e.action;
}

function minutesDepuis(iso: string | null): string {
  if (!iso) return "";
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60_000);
  if (!Number.isFinite(minutes) || minutes < 1) return " · à l'instant";
  return minutes < 60 ? ` · ${minutes} min` : ` · ${Math.floor(minutes / 60)} h`;
}

/** Équipage (ADR 0083) : qui travaille, sur quoi, et ce qui vous attend. Un clic mène à la
 * conversation de la tâche. En rail : une pastille par agent, le détail en info-bulle. */
export function Equipage({
  menu,
  agents,
  rail,
  surLien,
}: {
  menu: Menu | null;
  agents: EtatAgent[];
  rail: boolean;
  surLien?: () => void;
}) {
  const equipage = menu?.equipage;
  if (!equipage?.length) return null;
  const auTravail = equipage.filter((e) => e.etat !== "repos").length;
  const resume = `Équipage : ${auTravail} au travail sur ${equipage.length}`;
  return (
    <section className={`equipage${rail ? " equipage-rail" : ""}`} aria-label={resume}>
      {rail ? null : (
        <p className="groupe-navigation equipage-titre" aria-hidden="true">
          Équipage <span className="petit">{auTravail} au travail sur {equipage.length}</span>
        </p>
      )}
      <ul>
        {equipage.map((e) => {
          const presentation = ETATS_EQUIPAGE[e.etat];
          const texte = texteEquipier(e, agents.find((a) => a.nom === e.agent));
          const nom = `${e.agent} : ${texte}`;
          return (
            <li key={e.agent}>
              <AvecBulle texte={nom} actif={rail}>
                <Link
                  href={lienEquipier(e)}
                  className={`equipier etat-${e.etat}`}
                  aria-label={rail ? `${nom}${e.carte ? `, tâche « ${e.carte.titre} »` : ""}` : undefined}
                  onPress={surLien}
                >
                  <span className="equipier-icone" aria-hidden="true">
                    {rail ? <span className="equipier-initiale">{e.agent.slice(0, 1).toUpperCase()}</span> : null}
                    <Icone nom={presentation.icone} />
                  </span>
                  {rail ? null : (
                    <span className="equipier-texte">
                      <strong>{e.agent}</strong>
                      <span className="petit">
                        <span className="visuellement-cache">{presentation.libelle} : </span>
                        {texte}
                        {e.etat === "travaille" ? minutesDepuis(e.depuis) : ""}
                      </span>
                    </span>
                  )}
                </Link>
              </AvecBulle>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Résumé de l'équipage pour la barre du haut du téléphone : qui attend, qui travaille. */
export function ResumeEquipage({ menu, ouvrir }: { menu: Menu | null; ouvrir: () => void }) {
  const equipage = menu?.equipage ?? [];
  const attendent = equipage.filter((e) => e.etat === "attend").length;
  const travaillent = equipage.filter((e) => e.etat === "travaille" || e.etat === "controle").length;
  if (!attendent && !travaillent) return null;
  const libelle = [
    attendent ? `${attendent} ${attendent > 1 ? "attendent" : "attend"} votre accord` : "",
    travaillent ? `${travaillent} au travail` : "",
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <Button
      className={`bouton secondaire petit-bouton resume-equipage${attendent ? " attend" : ""}`}
      aria-label={`Équipage : ${libelle}`}
      onPress={ouvrir}
    >
      {attendent ? (
        <span className="resume-part">
          <Icone nom="pavillon" />
          {attendent}
        </span>
      ) : null}
      {travaillent ? (
        <span className="resume-part">
          <Icone nom="vague" />
          {travaillent}
        </span>
      ) : null}
    </Button>
  );
}

/** Conversations récentes (ADR 0078) : chacune rouvre son fil ; recherche dans toutes. */
export function ConversationsRecentes({ courante }: { courante: string | null }) {
  const { ecouter } = useDirect();
  const [liste, setListe] = useState<ResumeConversation[] | null>(null);
  const [recherche, setRecherche] = useState("");
  const lire = useCallback(() => {
    apiConversations
      .lister("", 8)
      .then((r) => setListe(r.conversations))
      .catch(() => setListe(null));
  }, []);
  useEffect(() => {
    lire();
    const minuterie = window.setInterval(lire, 60_000);
    window.addEventListener("estran:conversations", lire);
    return () => {
      window.clearInterval(minuterie);
      window.removeEventListener("estran:conversations", lire);
    };
  }, [lire]);
  useEffect(() => ecouter({ kanban: lire }), [ecouter, lire]);

  return (
    <nav className="recents" aria-labelledby="nav-recents">
      <p className="groupe-navigation" id="nav-recents">
        Conversations récentes
      </p>
      <form
        role="search"
        className="recherche-conversations"
        onSubmit={(e) => {
          e.preventDefault();
          window.location.hash = recherche.trim()
            ? `#/conversations/recherche/${encodeURIComponent(recherche.trim())}`
            : "#/conversations";
        }}
      >
        <label htmlFor="recherche-conversations" className="petit">
          Rechercher dans les conversations
        </label>
        <input
          id="recherche-conversations"
          type="search"
          value={recherche}
          onChange={(e) => setRecherche(e.target.value)}
        />
      </form>
      {liste?.length ? (
        <ul>
          {liste.map((c) => (
            <li key={c.id}>
              <a
                href={`#/conversation/${encodeURIComponent(c.id)}`}
                aria-current={c.id === courante ? "page" : undefined}
                title={c.titre}
              >
                <span className="recent-titre">{c.titre}</span>
                <span className={`petit recent-etat${c.accords_attendus ? " attend" : ""}`}>
                  {etatConversation(c)}
                </span>
              </a>
            </li>
          ))}
        </ul>
      ) : liste ? (
        <p className="petit attenue">Aucune conversation pour l'instant.</p>
      ) : null}
      <p className="petit">
        <a href="#/conversations">Toutes les conversations</a>
      </p>
    </nav>
  );
}

/** Dépense du mois, face au plafond mensuel de toute l'installation. */
export function BudgetMois({ menu }: { menu: Menu | null }) {
  const budget = menu?.budget_mois;
  if (!budget) return null;
  return (
    <div className="budget-mois petit">
      <Jauge
        libelle="Ce mois"
        valeur={Math.min(budget.consomme, budget.limite)}
        max={budget.limite}
        haut={budget.limite * 0.8}
        texte={`${montant(budget.consomme)} $ sur ${montant(budget.limite)} $`}
      />
    </div>
  );
}
