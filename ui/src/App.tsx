// Structure commune : lien d'évitement, barre latérale (marque, demande, navigation), contenu
// principal, pied de page. La navigation ne montre que l'usage courant ; réglages et outils
// techniques sont regroupés sous « Paramètres et technique » (ADR 0064).
// Navigation par fragment (#/kanban…) : chaque page a son titre de document (RGAA 8.6) et le
// focus passe au titre de la page après un changement, pour les lecteurs d'écran.

import { lazy, Suspense, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { useDirect } from "./direct";
import { useAcces } from "./Portail";
import { BudgetMois, ConversationsRecentes, useMenu } from "./composants/Barre";
import { LimiteErreur } from "./composants/LimiteErreur";
import { Icone } from "./icones/Icone";
import type { NomIcone } from "./icones/Icone";
import { PageAgents } from "./pages/Agents";
import { PageAccueil, PageConversation, PageConversations } from "./pages/Accueil";
import { TitreDynamique } from "./titre";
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
import { PageEmplacement } from "./pages/Emplacement";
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

function decoder(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

type Page = { chemin: string; titre: string; contenu: (chemin: string) => ReactNode; titreDe?: (chemin: string) => string };

const PAGES: Page[] = [
  // Usage courant : la navigation principale.
  { chemin: "/", titre: "Accueil", contenu: () => <PageAccueil /> },
  // Conversations de l'accueil (ADR 0078) : le titre vient de la conversation une fois lue.
  {
    chemin: "/conversation",
    titre: "Conversation",
    contenu: (chemin) => <PageConversation chemin={chemin} />,
    titreDe: () => "Conversation",
  },
  {
    chemin: "/conversations",
    titre: "Conversations",
    contenu: (chemin) => <PageConversations chemin={chemin} />,
    titreDe: (chemin) =>
      chemin.startsWith("/conversations/recherche/")
        ? `Conversations : « ${decoder(chemin.slice("/conversations/recherche/".length))} »`
        : "Conversations",
  },
  {
    chemin: "/kanban",
    titre: "Travaux en cours",
    // « /kanban/<agent> » ouvre le kanban de cet agent (lien après une demande, ADR 0059).
    contenu: (chemin) => <PageKanban agentInitial={decoder(chemin.split("/")[2] ?? "") || undefined} />,
    titreDe: (chemin) => {
      const agent = decoder(chemin.split("/")[2] ?? "");
      return agent ? `Travaux de ${agent}` : "Travaux en cours";
    },
  },
  {
    chemin: "/planification",
    titre: "Tâches planifiées",
    contenu: (chemin) => <PagePlanification chemin={chemin} />,
    titreDe: titrePlanification,
  },
  { chemin: "/connaissances", titre: "Connaissances", contenu: () => <PageConnaissances /> },
  { chemin: "/bible", titre: "Bible des projets", contenu: () => <PageBible /> },
  { chemin: "/agents", titre: "Agents", contenu: () => <PageAgents /> },
  { chemin: "/propositions", titre: "Propositions", contenu: () => <PagePropositions /> },
  // Paramètres et technique.
  { chemin: "/parametres", titre: "Paramètres et technique", contenu: () => <PageParametres /> },
  { chemin: "/apparence", titre: "Apparence", contenu: () => <PageApparence /> },
  { chemin: "/sauvegardes", titre: "Sauvegardes", contenu: () => <PageSauvegardes /> },
  { chemin: "/emplacement", titre: "Emplacement des données", contenu: () => <PageEmplacement /> },
  { chemin: "/tableau-de-bord", titre: "Tableau de bord", contenu: () => <PageTableauDeBord /> },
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
  { chemin: "/alertes", titre: "Alertes", contenu: () => <PageAlertes /> },
  {
    chemin: "/configuration",
    titre: "Configuration",
    contenu: (chemin) => <PageConfiguration chemin={chemin} />,
    titreDe: titreConfiguration,
  },
];

/** Entrées de la navigation principale, dans l'ordre. Propositions s'ouvre depuis l'accueil. */
const PRINCIPALES = ["/", "/kanban", "/planification", "/connaissances", "/bible", "/agents"];
/** Icône marine de chaque entrée du menu (ADR 0081). */
export const ICONES_PAGES: Record<string, NomIcone> = {
  "/": "cabane",
  "/kanban": "voilier",
  "/planification": "maree",
  "/connaissances": "nautile",
  "/bible": "carte",
  "/agents": "crabe",
  "/parametres": "gouvernail",
};
/** Pages d'usage courant hors du menu : les conversations et propositions. */
const COURANTES = ["/conversation", "/conversations", "/propositions"];

const tc = (nom: string) => TITRES_CONFIGURATION[nom] ?? nom;

type Lien = { chemin: string; titre: string; aide?: string };

/** « Paramètres et technique » : réglages d'usage, données, puis outils techniques. */
export const GROUPES_PARAMETRES: { id: string; titre: string; liens: Lien[] }[] = [
  {
    id: "utilisation",
    titre: "Utilisation",
    liens: [
      { chemin: "/apparence", titre: "Apparence", aide: "Thème, police, taille du texte, actualisation, dictée et lecture à voix haute." },
      { chemin: "/configuration/agents", titre: tc("agents"), aide: "Agents déclarés et leur rôle." },
      { chemin: "/configuration/modeles", titre: tc("modeles"), aide: "Modèles locaux et distants." },
      { chemin: "/configuration/budgets", titre: tc("budgets"), aide: "Plafonds de dépense." },
      {
        chemin: "/configuration/politique",
        titre: tc("politique"),
        aide: "Ce que les agents font seuls ou après accord.",
      },
      { chemin: "/configuration/estran", titre: tc("estran"), aide: "Langue, Telegram, e-mail." },
      { chemin: "/configuration/proactif", titre: tc("proactif"), aide: "Thèmes et budget de veille." },
    ],
  },
  {
    id: "donnees",
    titre: "Données",
    liens: [
      { chemin: "/emplacement", titre: "Emplacement des données", aide: "Où tout est rangé ; ouvrir le dossier, le déplacer sur un autre disque." },
      { chemin: "/sauvegardes", titre: "Sauvegardes", aide: "Points de sauvegarde, dépôt distant, migration." },
      { chemin: "/configuration/sources", titre: tc("sources"), aide: "Dossiers et dépôts indexés." },
    ],
  },
  {
    id: "technique",
    titre: "Technique",
    liens: [
      { chemin: "/tableau-de-bord", titre: "Tableau de bord", aide: "Activité et santé en un coup d'œil." },
      { chemin: "/couts", titre: "Coûts", aide: "Dépenses par agent et par modèle." },
      { chemin: "/machine", titre: "Machine", aide: "Processeur, mémoire, disque." },
      { chemin: "/observation", titre: "Observation", aide: "Boucles, contexte, routage, RAG." },
      { chemin: "/journal", titre: "Journal", aide: "Événements des agents." },
      { chemin: "/debogage", titre: "Débogage", aide: "Journaux techniques et niveaux." },
      { chemin: "/alertes", titre: "Alertes", aide: "Alertes ouvertes et règles." },
      { chemin: "/configuration", titre: "Configuration", aide: "Tous les fichiers de configuration." },
    ],
  },
];

function PageParametres() {
  return (
    <>
      <p>Les réglages et les outils techniques, à l'écart du travail quotidien.</p>
      {GROUPES_PARAMETRES.map((g) => (
        <section key={g.id} aria-labelledby={`parametres-${g.id}`} className="carte-surface">
          <h2 id={`parametres-${g.id}`}>{g.titre}</h2>
          <ul className="liste-parametres">
            {g.liens.map((l) => (
              <li key={l.chemin}>
                <a href={`#${l.chemin}`}>{l.titre}</a>
                {l.aide ? <span className="petit attenue"> {l.aide}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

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
  const menu = useMenu();
  const [titreDynamique, setTitreDynamique] = useState<string | null>(null);

  useEffect(() => {
    const suivre = () => setChemin(cheminCourant());
    window.addEventListener("hashchange", suivre);
    return () => window.removeEventListener("hashchange", suivre);
  }, []);

  // « /observation/<vue>/… » : une page à sous-pages.
  const page = [...PAGES, ...ANNEXES].find((p) => p.chemin === chemin || (p.titreDe && chemin.startsWith(`${p.chemin}/`)));
  const titrePage =
    page?.chemin === "/conversation" && titreDynamique
      ? titreDynamique
      : page
        ? (page.titreDe?.(chemin) ?? page.titre)
        : "Page introuvable";
  const dansParametres =
    !!page && !PRINCIPALES.includes(page.chemin) && !COURANTES.includes(page.chemin) && !ANNEXES.includes(page);
  const conversationCourante = chemin.startsWith("/conversation/") ? decoder(chemin.split("/")[2] ?? "") : null;
  // Lien de la sous-navigation : page exacte, ou sous-page (« /observation/rag »), sauf le lien
  // « Configuration » qui ne vaut que pour la liste des fichiers.
  const lienCourant = (c: string) =>
    chemin === c || (c !== "/configuration" && c.split("/").length === 2 && chemin.startsWith(`${c}/`));

  useEffect(() => {
    document.title = `${titrePage} – Estran`;
  }, [titrePage]);

  useEffect(() => {
    if (premier.current) {
      premier.current = false;
      return;
    }
    titre.current?.focus();
  }, [chemin]);

  return (
    <>
      <a className="evitement" href="#contenu">
        Aller au contenu
      </a>
      <div className="coquille">
        <header className="entete">
          <p className="marque">
            <span className="marque-nom">Estran</span>
          </p>
          <a className="bouton petit-bouton nouvelle" href="#/">
            <Icone nom="bouteille" />
            Nouvelle conversation
          </a>
          <nav aria-label="Navigation principale">
            <ul className="navigation">
              {PRINCIPALES.map((c) => {
                const p = PAGES.find((x) => x.chemin === c)!;
                return (
                  <li key={c}>
                    <a href={`#${c}`} aria-current={p === page ? "page" : undefined}>
                      <Icone nom={ICONES_PAGES[c]!} />
                      {p.titre}
                    </a>
                  </li>
                );
              })}
            </ul>
            <ul className="navigation navigation-parametres">
              <li>
                <a
                  href="#/parametres"
                  aria-current={page?.chemin === "/parametres" ? "page" : undefined}
                  className={dansParametres ? "ouvert" : undefined}
                >
                  <Icone nom="gouvernail" />
                  Paramètres et technique
                  {alertesOuvertes > 0 ? (
                    <span className="compteur">
                      {" "}
                      {alertesOuvertes}
                      <span className="visuellement-cache"> alertes ouvertes</span>
                    </span>
                  ) : null}
                </a>
                {dansParametres ? (
                  <div className="sous-navigation">
                    {GROUPES_PARAMETRES.map((g) => (
                      <div key={g.id}>
                        <p className="groupe-navigation" id={`nav-${g.id}`}>
                          {g.titre}
                        </p>
                        <ul aria-labelledby={`nav-${g.id}`}>
                          {g.liens.map((l) => (
                            <li key={l.chemin}>
                              <a href={`#${l.chemin}`} aria-current={lienCourant(l.chemin) ? "page" : undefined}>
                                {l.titre}
                                {l.chemin === "/alertes" && alertesOuvertes > 0 ? (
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
                      </div>
                    ))}
                  </div>
                ) : null}
              </li>
            </ul>
          </nav>
          <ConversationsRecentes courante={conversationCourante} />
          <div className="entete-pied">
            <BudgetMois menu={menu} />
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
          </div>
        </header>
        <div className="coquille-contenu">
          <main id="contenu" tabIndex={-1}>
            <h1 ref={titre} tabIndex={-1}>
              {titrePage}
            </h1>
            {page ? (
              <LimiteErreur key={page.chemin} titre={page.titre}>
                <TitreDynamique.Provider value={setTitreDynamique}>
                  <Suspense fallback={<p>Chargement de la page…</p>}>{page.contenu(chemin)}</Suspense>
                </TitreDynamique.Provider>
              </LimiteErreur>
            ) : (
              <p>
                Cette page n'existe pas. <a href="#/">Revenir à l'accueil</a>.
              </p>
            )}
          </main>
          <footer className="pied petit attenue">
            <p>
              Estran {etat?.version ?? ""} · <a href="#/plan">Plan du site</a> ·{" "}
              <a href="#/accessibilite">Accessibilité : {ETAT_CONFORMITE}</a>
            </p>
          </footer>
        </div>
      </div>
    </>
  );
}
