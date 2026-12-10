// Structure commune : lien d'évitement, en-tête, navigation, contenu principal, pied de page.
// Navigation par fragment (#/kanban…) : chaque page a son titre de document (RGAA 8.6) et le
// focus passe au titre de la page après un changement, pour les lecteurs d'écran.

import { lazy, Suspense, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { useDirect } from "./direct";
import { useAcces } from "./Portail";
import { BoutonDemande } from "./composants/Demande";
import { LimiteErreur } from "./composants/LimiteErreur";
import { PageAgents } from "./pages/Agents";
import { PageAlertes } from "./pages/Alertes";
import { PageApparence } from "./pages/Apparence";
import { PageBible } from "./pages/Bible";
import { PageConnaissances } from "./pages/Connaissances";
import { PageAccessibilite, PagePlan, ETAT_CONFORMITE } from "./pages/Accessibilite";
import { PageConfiguration, titreConfiguration, TITRES_CONFIGURATION } from "./pages/Configuration";
import { PageJournal } from "./pages/Journal";
import { PageKanban } from "./pages/Kanban";
import { PagePlanification, titrePlanification } from "./pages/Planification";
import { PagePropositions } from "./pages/Propositions";
import { PageSauvegardes } from "./pages/Sauvegardes";
import { PageTableauDeBord } from "./pages/TableauDeBord";
import { titreObservation, TITRES_VUES } from "./pages/observation/titres";
import { PageDebogage, SOUS_PAGES as SOUS_PAGES_DEBOGAGE, titreDebogage } from "./pages/debogage/Debogage";

// Pages à graphiques chargées à la demande : ECharts ne pèse que sur ces pages. Un échec de
// chargement est réessayé une fois (cœur en train de redémarrer), puis montré par la limite
// d'erreur de la page au lieu d'emporter toute l'interface (ADR 0053).
function aLaDemande<T>(charger: () => Promise<T>): () => Promise<T> {
  return () =>
    charger().catch(
      () => new Promise<T>((resolu, rejete) => window.setTimeout(() => charger().then(resolu, rejete), 1000)),
    );
}
const PageCouts = lazy(aLaDemande(() => import("./pages/Couts").then((m) => ({ default: m.PageCouts }))));
const PageMachine = lazy(aLaDemande(() => import("./pages/Machine").then((m) => ({ default: m.PageMachine }))));
const PageObservation = lazy(
  aLaDemande(() => import("./pages/observation/Observation").then((m) => ({ default: m.PageObservation }))),
);

type Page = { chemin: string; titre: string; contenu: (chemin: string) => ReactNode; titreDe?: (chemin: string) => string };

const PAGES: Page[] = [
  { chemin: "/tableau-de-bord", titre: "Tableau de bord", contenu: () => <PageTableauDeBord /> },
  { chemin: "/", titre: "Agents", contenu: () => <PageAgents /> },
  {
    chemin: "/kanban",
    titre: "Kanban",
    // « /kanban/<agent> » ouvre le kanban de cet agent (lien après une demande, ADR 0059).
    contenu: (chemin) => <PageKanban agentInitial={decodeURIComponent(chemin.split("/")[2] ?? "") || undefined} />,
    titreDe: (chemin) => {
      const agent = decodeURIComponent(chemin.split("/")[2] ?? "");
      return agent ? `Kanban de ${agent}` : "Kanban";
    },
  },
  { chemin: "/propositions", titre: "Propositions", contenu: () => <PagePropositions /> },
  { chemin: "/bible", titre: "Bible des projets", contenu: () => <PageBible /> },
  { chemin: "/connaissances", titre: "Connaissances", contenu: () => <PageConnaissances /> },
  {
    chemin: "/planification",
    titre: "Tâches planifiées",
    contenu: (chemin) => <PagePlanification chemin={chemin} />,
    titreDe: titrePlanification,
  },
  { chemin: "/alertes", titre: "Alertes", contenu: () => <PageAlertes /> },
  { chemin: "/couts", titre: "Coûts", contenu: () => <PageCouts /> },
  { chemin: "/machine", titre: "Machine", contenu: () => <PageMachine /> },
  {
    chemin: "/observation",
    titre: "Observation",
    contenu: (chemin) => <PageObservation chemin={chemin} />,
    titreDe: (chemin) => `Observation : ${titreObservation(chemin)}`,
  },
  { chemin: "/journal", titre: "Journal", contenu: () => <PageJournal /> },
  {
    chemin: "/debogage",
    titre: "Débogage",
    contenu: (chemin) => <PageDebogage chemin={chemin} />,
    titreDe: titreDebogage,
  },
  { chemin: "/sauvegardes", titre: "Sauvegardes", contenu: () => <PageSauvegardes /> },
  { chemin: "/apparence", titre: "Apparence", contenu: () => <PageApparence /> },
  {
    chemin: "/configuration",
    titre: "Configuration",
    contenu: (chemin) => <PageConfiguration chemin={chemin} />,
    titreDe: titreConfiguration,
  },
];

// Pages hors de la navigation principale, liées depuis le pied de chaque page (RGAA 12.4).
const ANNEXES: Page[] = [
  { chemin: "/plan", titre: "Plan du site", contenu: () => <PagePlan pages={plan()} /> },
  { chemin: "/accessibilite", titre: "Déclaration d'accessibilité", contenu: () => <PageAccessibilite /> },
];

function plan() {
  const sous: Record<string, { chemin: string; titre: string }[]> = {
    "/observation": TITRES_VUES.map((v) => ({ chemin: `/observation/${v.id}`, titre: v.titre })),
    "/debogage": SOUS_PAGES_DEBOGAGE.map((v) => ({ chemin: `/debogage/${v.id}`, titre: v.titre })),
    "/configuration": Object.entries(TITRES_CONFIGURATION).map(([nom, titre]) => ({
      chemin: `/configuration/${nom}`,
      titre,
    })),
  };
  return [...PAGES, ...ANNEXES].map((p) => ({ chemin: p.chemin, titre: p.titre, sous: sous[p.chemin] }));
}

function cheminCourant(): string {
  const fragment = window.location.hash.replace(/^#/, "");
  return fragment.startsWith("/") ? fragment : "/";
}

export function App() {
  const [chemin, setChemin] = useState(cheminCourant);
  const titre = useRef<HTMLHeadingElement>(null);
  const premier = useRef(true);
  const { connecte, etat, alertesOuvertes } = useDirect();
  const acces = useAcces();

  useEffect(() => {
    const suivre = () => setChemin(cheminCourant());
    window.addEventListener("hashchange", suivre);
    return () => window.removeEventListener("hashchange", suivre);
  }, []);

  // « /observation/<vue>/… » : une page à sous-pages.
  const page = [...PAGES, ...ANNEXES].find((p) => p.chemin === chemin || (p.titreDe && chemin.startsWith(`${p.chemin}/`)));
  const titrePage = page ? (page.titreDe?.(chemin) ?? page.titre) : "Page introuvable";

  useEffect(() => {
    document.title = `${titrePage} – Estran`;
    if (premier.current) {
      premier.current = false;
      return;
    }
    titre.current?.focus();
  }, [titrePage]);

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
                  {p.chemin === "/alertes" && alertesOuvertes > 0 ? (
                    <span className="compteur">
                      {" "}
                      {alertesOuvertes}
                      <span className="visuellement-cache"> ouvertes</span>
                    </span>
                  ) : null}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <BoutonDemande />
        <p className="petit connexion">
          <span className={`pastille ${etat?.superviseur.en_marche ? "succes" : "attenue"}`}>
            {etat?.superviseur.en_marche ? "Superviseur en marche" : "Superviseur arrêté"}
          </span>{" "}
          {connecte ? null : <span className="attenue">(actualisation en direct interrompue)</span>}
        </p>
        {acces.authentification ? (
          <Button className="bouton secondaire petit-bouton" onPress={() => void acces.deconnecter()}>
            Se déconnecter
          </Button>
        ) : null}
      </header>
      <main id="contenu" tabIndex={-1}>
        <h1 ref={titre} tabIndex={-1}>
          {titrePage}
        </h1>
        {page ? (
          <LimiteErreur key={page.chemin} titre={page.titre}>
            <Suspense fallback={<p>Chargement de la page…</p>}>{page.contenu(chemin)}</Suspense>
          </LimiteErreur>
        ) : (
          <p>
            Cette page n'existe pas. <a href="#/">Revenir aux agents</a>.
          </p>
        )}
      </main>
      <footer className="pied petit attenue">
        <p>
          Estran {etat?.version ?? ""} · <a href="#/plan">Plan du site</a> ·{" "}
          <a href="#/accessibilite">Accessibilité : {ETAT_CONFORMITE}</a>
        </p>
      </footer>
    </>
  );
}
