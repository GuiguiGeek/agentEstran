// Barre latérale (ADR 0064, 0078) : les conversations récentes, pour y revenir en un clic, et
// la dépense du mois face au plafond de budgets.yaml. Relue à chaque changement du kanban.

import { useCallback, useEffect, useState } from "react";
import { api, apiConversations, montant } from "../api";
import type { Menu, ResumeConversation } from "../api";
import { etatConversation } from "../pages/Accueil";
import { useDirect } from "../direct";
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
  useEffect(() => ecouter({ kanban: lire }), [ecouter, lire]);
  return menu;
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
