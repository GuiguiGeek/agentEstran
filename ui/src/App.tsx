// Structure commune : lien d'évitement, en-tête, navigation, contenu principal, pied de page.
// Navigation par fragment (#/kanban…) : chaque page a son titre de document (RGAA 8.6) et le
// focus passe au titre de la page après un changement, pour les lecteurs d'écran.

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useDirect } from "./direct";
import { PageAgents } from "./pages/Agents";
import { PageApparence } from "./pages/Apparence";
import { PageJournal } from "./pages/Journal";
import { PageKanban } from "./pages/Kanban";
import { PageSauvegardes } from "./pages/Sauvegardes";

type Page = { chemin: string; titre: string; contenu: () => ReactNode };

const PAGES: Page[] = [
  { chemin: "/", titre: "Agents", contenu: () => <PageAgents /> },
  { chemin: "/kanban", titre: "Kanban", contenu: () => <PageKanban /> },
  { chemin: "/journal", titre: "Journal", contenu: () => <PageJournal /> },
  { chemin: "/sauvegardes", titre: "Sauvegardes", contenu: () => <PageSauvegardes /> },
  { chemin: "/apparence", titre: "Apparence", contenu: () => <PageApparence /> },
];

function cheminCourant(): string {
  const fragment = window.location.hash.replace(/^#/, "");
  return fragment.startsWith("/") ? fragment : "/";
}

export function App() {
  const [chemin, setChemin] = useState(cheminCourant);
  const titre = useRef<HTMLHeadingElement>(null);
  const premier = useRef(true);
  const { connecte, etat } = useDirect();

  useEffect(() => {
    const suivre = () => setChemin(cheminCourant());
    window.addEventListener("hashchange", suivre);
    return () => window.removeEventListener("hashchange", suivre);
  }, []);

  const page = PAGES.find((p) => p.chemin === chemin);

  useEffect(() => {
    document.title = `${page?.titre ?? "Page introuvable"} – Estran`;
    if (premier.current) {
      premier.current = false;
      return;
    }
    titre.current?.focus();
  }, [page]);

  return (
    <>
      <a className="evitement" href="#contenu">
        Aller au contenu
      </a>
      <header className="entete">
        <p className="marque">
          <span className="marque-nom">Estran</span>
          <span className="petit attenue"> · agent autonome</span>
        </p>
        <nav aria-label="Navigation principale">
          <ul className="navigation">
            {PAGES.map((p) => (
              <li key={p.chemin}>
                <a href={`#${p.chemin}`} aria-current={p === page ? "page" : undefined}>
                  {p.titre}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <p className="petit connexion">
          <span className={`pastille ${etat?.superviseur.en_marche ? "succes" : "attenue"}`}>
            {etat?.superviseur.en_marche ? "Superviseur en marche" : "Superviseur arrêté"}
          </span>{" "}
          {connecte ? null : <span className="attenue">(actualisation en direct interrompue)</span>}
        </p>
      </header>
      <main id="contenu" tabIndex={-1}>
        <h1 ref={titre} tabIndex={-1}>
          {page?.titre ?? "Page introuvable"}
        </h1>
        {page ? (
          page.contenu()
        ) : (
          <p>
            Cette page n'existe pas. <a href="#/">Revenir aux agents</a>.
          </p>
        )}
      </main>
      <footer className="pied petit attenue">
        <p>Estran {etat?.version ?? ""} · interface locale, accessible au clavier et aux lecteurs d'écran.</p>
      </footer>
    </>
  );
}
