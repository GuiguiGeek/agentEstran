// Accès à l'API locale. Toute écriture porte l'en-tête X-Estran (protection CSRF côté API).

export type EtatAgent = {
  nom: string;
  etat: string;
  pid?: number | null;
  demarre_le?: string | null;
  dernier_battement?: string | null;
  redemarrages?: number;
  derniere_erreur?: string | null;
  motif_suspension?: string | null;
  prochaine_relance_s?: number | null;
};

export type Etat = {
  version: string;
  superviseur: {
    en_marche: boolean;
    pid?: number | null;
    demarre_le?: string | null;
    mis_a_jour_le?: string | null;
    config?: { erreur?: string | null; redemarrage_requis?: boolean } | null;
  };
  commandes_disponibles: boolean;
  agents: EtatAgent[];
};

export type Carte = {
  id: string;
  projet: string;
  titre: string;
  description: string;
  etat: string;
  priorite: number;
  niveau?: string | null;
  criteres: string[];
  agent?: string | null;
  motif?: string | null;
  nb_escalades: number;
  verrou_agent?: string | null;
  auteur?: string;
  parent?: string | null;
  /** Épopée de rattachement (ADR 0093). */
  epopee?: string | null;
  transitions: string[];
  /** Extrait du livrable de la dernière boucle, pour une carte conclue (ADR 0057). */
  livrable?: string;
  /** Ce qui se passe, en une ligne (ADR 0083) : « Écrit docs/a.md », « Attend votre accord… ». */
  resume?: string;
  /** Fichiers produits encore présents d'une carte terminée (ADR 0084). */
  fichiers?: string[];
  /** Carte suivie dans une conversation de l'accueil (ADR 0078). */
  conversation?: boolean;
};

/** Objectif de plusieurs cartes ; statut et avancement calculés des cartes (ADR 0093). */
export type Epopee = {
  id: string;
  projet: string;
  titre: string;
  description: string;
  dependances: string[];
  statut: "a_faire" | "en_cours" | "bloque" | "termine";
  terminees: number;
  total: number;
  avancement: number;
  /** Agent dont le kanban porte l'épopée (ajouté par la planche commune). */
  agent?: string;
};

export type Kanban = {
  agent: string;
  etats: { id: string; libelle: string }[];
  projets: string[];
  cartes: Carte[];
  epopees?: Epopee[];
  /** Tentatives au plus par carte : la première, plus les escalades de routage.yaml. */
  tentatives_max?: number;
};

export type Span = {
  id: string;
  debut: string | null;
  duree_ms: number | null;
  statut: string;
  module: string;
  nom: string;
  agent: string | null;
  projet: string | null;
  carte: string | null;
  attributs: Record<string, unknown>;
};

export type Reglages = {
  taille_texte: number;
  police: "theme" | "lisibilite" | "dyslexie";
  schema_couleurs: "systeme" | "clair" | "sombre";
  contraste: "systeme" | "normal" | "eleve";
  sombre_attenue: boolean;
  animations: "systeme" | "reduites" | "normales";
  decorations: boolean;
  [cle: string]: unknown;
};

export type Actualisation = {
  flux_s: number;
  tableau_de_bord_s: number;
  agents_s: number;
  machine_s: number;
  planification_s: number;
  observation_s: number;
};

export type ConfigInterface = {
  version_format: number;
  theme: string;
  langue: string;
  reglages: Reglages;
  actualisation?: Actualisation;
  voix?: ReglagesVoix;
};

/** Dialogue vocal (interface.yaml, ADR 0074). */
export type ReglagesVoix = {
  transcription_adresse: string | null;
  transcription_format: "whisper.cpp" | "openai";
  transcription_modele: string;
  langue: string;
  lecture_auto: boolean;
  vitesse: number;
  voix: string | null;
};

export type EtatDepot = {
  disponible: boolean;
  coffre?: string;
  relie?: boolean;
  url?: string | null;
  github?: boolean;
  frequence?: string;
  frequence_libelle?: string;
  chiffrement?: boolean;
  cle?: string | null;
  jeton_present?: boolean;
  derniere?: string | null;
  derniere_erreur?: string | null;
};

export type PointSauvegarde = {
  id: string;
  nom: string;
  type: string;
  declencheur: string;
  cree_le: string;
  etiquette: string | null;
  commit: string | null;
  resume: string;
  agent: string | null;
  carte: string | null;
};

export type DetectionSecret = {
  chemin: string;
  ligne: number;
  regle: string;
  empreinte: string;
};

/** Dernier point de sauvegarde non créé, tant qu'aucun n'a réussi depuis (ADR 0058). */
export type EchecSauvegarde = {
  date: string;
  nom: string;
  type: string;
  declencheur: string;
  agent: string | null;
  carte: string | null;
  erreur: string;
  detections: DetectionSecret[];
  detections_total: number;
};

export type Alerte = {
  id: string;
  regle: string;
  cle: string;
  gravite: "info" | "avertissement" | "critique";
  titre: string;
  detail: string;
  agent: string | null;
  occurrences: number;
  ouverte_le: string | null;
  vue_le: string | null;
  notifiee_le: string | null;
  acquittee_le: string | null;
  resolue_le: string | null;
  active: boolean;
};

export type Alertes = { acquittement_disponible: boolean; actives: Alerte[]; historique: Alerte[] };

export type PointMachine = {
  instant: string;
  cpu: number;
  ram: number;
  disque: number;
  temperature: number | null;
};

export type Machine = {
  tranche_s: number;
  points: PointMachine[];
  dernier: {
    instant: string;
    cpu: number;
    ram: number;
    ram_utilisee_mo: number;
    ram_totale_mo: number;
    disque: number;
    disque_libre_go: number;
    temperature: number | null;
  } | null;
};

export type TotalCout = { nom: string; cout: number; tokens: number };

export type EtatBudget = {
  portee: string;
  cible: string | null;
  periode: string;
  mesure: string;
  consomme: number;
  limite: number;
  fraction: number;
  libelle: string;
};

export type Couts = {
  jours: string[];
  series: { nom: string; valeurs: number[] }[];
  par_modele: TotalCout[];
  par_agent: TotalCout[];
  par_projet: TotalCout[];
  total: number;
  tokens: number;
  budgets: EtatBudget[] | null;
};

export type Declencheur = {
  nom: string;
  type: string;
  agent: string;
  projet: string;
  actif: boolean;
  description: string;
  prochaine: string | null;
  derniere: string | null;
  declenchements: number;
  ignores: number;
  resume_cout: string;
};

/** Barre latérale (ADR 0064) : budget mensuel de l'installation. */
/** Ce que fait un agent (ADR 0083), pour la barre latérale. */
export type Equipier = {
  agent: string;
  etat: "travaille" | "attend" | "controle" | "bloque" | "repos";
  carte: { id: string; titre: string; conversation: boolean } | null;
  /** Ce qui se passe, en une ligne : « Écrit docs/adr/0083.md », « Attend votre accord : … ». */
  action: string;
  depuis: string | null;
  /** Cartes actives de l'agent (en cours, en attente, en validation, bloquées). */
  actives: number;
};

export type Menu = {
  budget_mois: { consomme: number; limite: number } | null;
  equipage?: Equipier[];
};

export type Proposition = Carte & { agent: string; rapport: string | null; cree_le?: string };

export type Theme = { id: string; nom: string; description: string; mode: string };

// --- Vues détaillées du monitoring (lot 5, ADR 0037) -------------------------------------

export type FiltresVue = {
  minutes: number;
  agent?: string;
  projet?: string;
  carte?: string;
  module?: string;
};

export type NoeudModule = {
  agent: string;
  module: string;
  etat: "actif" | "inactif" | "erreur";
  spans: number;
  erreurs: number;
  dernier: string | null;
};

export type CarteComposants = {
  agents: { nom: string; cle: string; etat: string }[];
  modules: NoeudModule[];
  flux: { agent: string; de: string; vers: string; nombre: number }[];
};

export type SpanChrono = {
  id: string;
  trace: string;
  module: string;
  nom: string;
  agent: string;
  carte: string | null;
  debut: string;
  duree_ms: number;
  statut: string;
};

export type Chronologie = { debut: string; fin: string; total: number; tronque: boolean; spans: SpanChrono[] };

export type SpanTrace = SpanChrono & {
  parent: string | null;
  projet: string | null;
  fin: string | null;
  attributs: Record<string, unknown>;
};

export type Trace = { trace: string; spans: SpanTrace[] };

export type VueContexte = {
  tours: { instant: string; agent: string; carte: string | null; tokens: number }[];
  compactions: {
    instant: string;
    agent: string;
    carte: string | null;
    avant: number | null;
    apres: number | null;
    seuil: number | null;
    etapes: string[];
    retires: number | null;
  }[];
  seuil: number | null;
};

export type VueRoutage = {
  niveaux: { niveau: string; boucles: number; conclues: number; reussies: number; taux_reussite: number | null }[];
  escalades: number;
  flux: { initial: string; final: string; cartes: number }[];
};

export type EssaiRag = {
  duree_ms: number;
  contributions: { niveau: string; resultats: number }[];
  resultats: {
    rang: number;
    source: string;
    chemin: string;
    titres: string[];
    score: number;
    niveaux: string[];
    extrait: string;
  }[];
};

export type VueRag = {
  requetes: number;
  erreurs: number;
  contributions: { niveau: string; candidats: number }[];
  latences: { tranche: string; requetes: number }[];
  sources: {
    agent: string;
    source: string;
    derniere: string | null;
    statut: string;
    duree_ms: number | null;
    documents: number | null;
    nouvelles: number | null;
    supprimees: number | null;
  }[];
};

export type VueMemoire = {
  jours: string[];
  ecritures: { cible: string; valeurs: number[] }[];
  etages: { etage: string; souvenirs: number }[];
  file_validation: { id: string; agent: string; cree_le: string | null; motif: string; projet: string | null; resume: string }[];
};

export type VueKanban = {
  par_etat: { etat: string; cartes: number }[];
  jours: string[];
  debit: number[];
  flux_cumule: { creees: number[]; terminees: number[] };
  flux_par_etat: { etat: string; valeurs: number[] }[];
  temps_cycle_h: { cartes: number; median: number | null; max: number | null };
};

export type VueInterAgents = {
  liens: { de: string; vers: string; messages: number }[];
  fils: { fil: string; canal: string; espace: string; messages: number; dernier: string | null; participants: string[] }[];
  forum: { auteur: string; canal: string; instant: string | null; type: string; extrait: string }[];
};

export type MessageTour = {
  role: string;
  contenu: string;
  appels_outils: { nom?: string; arguments?: unknown }[];
};

/** Tout ce qu'une carte a produit (ADR 0060). */
export type DetailCarte = {
  carte: Carte;
  boucles: RecuBoucle[];
  actions: {
    boucle: string;
    outil: string;
    statut: string;
    date: string | null;
    parametres: Record<string, unknown>;
    resultat: string;
  }[];
  fichiers: { chemin: string; operation: "ecrit" | "supprime"; date: string | null }[];
  notifications: { texte: string; statut: string; date: string | null }[];
  approbations: {
    id: string;
    nature: string;
    outil: string | null;
    parametres: Record<string, unknown> | null;
    categories: string[] | null;
    raison: string;
    consequences: string;
    cout_estime: number | null;
    cree_le: string | null;
    expiration: string | null;
    reponse: string | null;
    auteur: string | null;
    canal: string | null;
    commentaire: string;
    repondu_le: string | null;
  }[];
};

export type FichierCarte = {
  chemin: string;
  taille: number;
  tronque: boolean;
  binaire: boolean;
  contenu: string;
};

export type RecuBoucle = {
  boucle: string;
  debut: string | null;
  statut: string;
  /** Historique des tours : réponses du modèle, appels et résultats d'outils. */
  tours?: { rang: number; messages: MessageTour[] }[];
  recu: {
    statut: string;
    motif?: string;
    niveau?: string | null;
    modeles?: string[];
    duree_s?: number;
    tours?: number;
    tokens_entree?: number;
    tokens_sortie?: number;
    cout?: number;
    actions?: Record<string, unknown>[];
    decisions?: Record<string, unknown>[];
    sources?: string[];
    /** Livrable : la réponse finale de la boucle (ADR 0057). */
    resultat?: string;
    verdict?: { valide: boolean; score: number; motif: string } | null;
    delegations?: Record<string, unknown>[];
    sous_agents?: Record<string, unknown>[];
  } | null;
};

function parametresVue(f: FiltresVue): string {
  const p = new URLSearchParams({ minutes: String(f.minutes) });
  for (const cle of ["agent", "projet", "carte", "module"] as const) {
    const v = f[cle];
    if (v) p.set(cle, v);
  }
  return p.toString();
}

export type CauseErreur = { cause: string; resolution: string };
export type Explication = { causes: CauseErreur[]; detail?: string | null };

export class ErreurApi extends Error {
  constructor(
    message: string,
    readonly statut: number,
    readonly explication: Explication | null = null,
  ) {
    super(message);
  }
}

// Dernières explications, retrouvées d'après le message affiché par une page (MessageErreur).
const explications = new Map<string, Explication>();

export function explicationDe(message: string): Explication | null {
  return explications.get(message) ?? null;
}

function retenir(erreur: ErreurApi): ErreurApi {
  if (erreur.explication) {
    explications.set(erreur.message, erreur.explication);
    if (explications.size > 50) explications.delete(explications.keys().next().value as string);
  }
  return erreur;
}

const RELANCER: CauseErreur = {
  cause: "Le cœur d'Estran est arrêté ou en train de redémarrer.",
  resolution:
    "Attendez quelques secondes puis réessayez. Dans l'application de bureau : icône d'Estran près de l'horloge, « Relancer le cœur ». Sans elle : relancez « estran superviseur ».",
};

/** Explications par code HTTP quand l'API n'en donne pas (ADR 0053). */
export function explicationParStatut(statut: number, chemin: string): Explication | null {
  const journal: CauseErreur = {
    cause: "Une erreur interne s'est produite dans le cœur.",
    resolution:
      "Ouvrez la page Débogage (niveau ERROR) ou le fichier journaux/superviseur.log du dossier de données pour en voir l'origine, puis réessayez.",
  };
  switch (statut) {
    case 0:
      return {
        causes: [
          RELANCER,
          {
            cause: "Le cœur a changé de port (le port habituel était pris au démarrage).",
            resolution:
              "Rechargez la page depuis l'application de bureau, ou ouvrez l'adresse indiquée dans interface.json du dossier de données.",
          },
          {
            cause: "Un antivirus ou un pare-feu bloque la connexion locale.",
            resolution: "Autorisez estran-coeur (ou python) sur l'adresse 127.0.0.1 dans votre antivirus.",
          },
        ],
      };
    case 401:
      return {
        causes: [
          {
            cause: "La session a expiré (2 h sans activité, 12 h au plus) ou a été fermée ailleurs.",
            resolution: "Reconnectez-vous avec le mot de passe ou une clé d'accès.",
          },
        ],
      };
    case 403:
      return {
        causes: [
          {
            cause: "La requête ne vient pas de l'interface d'Estran (protection contre les sites tiers).",
            resolution: "Ouvrez l'interface par son adresse locale (http://localhost:<port>/) et réessayez.",
          },
        ],
      };
    case 404:
      return {
        causes: [
          {
            cause: "L'élément demandé n'existe plus (supprimé, ou agent renommé).",
            resolution: "Rechargez la page pour repartir de l'état actuel.",
          },
          {
            cause: "L'interface et le cœur n'ont pas la même version.",
            resolution: "Rechargez la page (Ctrl+F5) ; si l'erreur persiste, réinstallez la même version partout.",
          },
        ],
      };
    case 409:
      return {
        causes: [
          {
            cause: "Quelqu'un d'autre (un agent, une autre fenêtre) a modifié la même chose entre-temps.",
            resolution: "Rechargez la page et refaites l'action sur l'état à jour.",
          },
        ],
      };
    case 421:
      return {
        causes: [
          {
            cause: "L'interface est ouverte sous un nom que le cœur ne reconnaît pas (protection contre le rebond DNS).",
            resolution: "Ouvrez http://localhost:<port>/ ou http://127.0.0.1:<port>/.",
          },
        ],
      };
    case 422:
      return {
        causes: [
          {
            cause: "Une valeur du formulaire est refusée par le cœur.",
            resolution: "Corrigez les champs signalés, puis réessayez.",
          },
        ],
      };
    case 429:
      return {
        causes: [
          {
            cause: "Trop d'essais en peu de temps (protection contre les attaques).",
            resolution: "Patientez une minute avant de réessayer.",
          },
        ],
      };
    case 503:
      return {
        causes: [
          {
            cause: "Cette action est faite par le superviseur, qui ne tourne pas : l'interface est servie seule (« estran interface »).",
            resolution: "Lancez « estran superviseur » (ou l'application de bureau), puis réessayez.",
          },
          RELANCER,
        ],
      };
    default:
      return statut >= 500 ? { causes: [journal, RELANCER], detail: `${statut} sur ${chemin}` } : null;
  }
}

type CorpsErreur = {
  detail?: unknown;
};

export async function requete<T>(chemin: string, init?: RequestInit): Promise<T> {
  let reponse: Response;
  try {
    reponse = await fetch(chemin, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.method && init.method !== "GET" ? { "X-Estran": "1" } : {}),
        ...init?.headers,
      },
    });
  } catch (e) {
    const explication = explicationParStatut(0, chemin);
    throw retenir(
      new ErreurApi("Le cœur d'Estran ne répond pas.", 0, {
        causes: explication?.causes ?? [],
        detail: `${(e as Error).name}: ${(e as Error).message} (${chemin})`,
      }),
    );
  }
  if (!reponse.ok) {
    let message = `Erreur ${reponse.status}`;
    let explication: Explication | null = null;
    try {
      const corps = (await reponse.json()) as CorpsErreur;
      const detail = corps.detail;
      if (typeof detail === "string") message = detail;
      else if (Array.isArray(detail)) {
        message = "Données refusées : vérifiez le formulaire.";
        explication = {
          causes: [],
          detail: detail
            .map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).join(".")} : ${d.msg ?? ""}`)
            .join("\n"),
        };
      } else if (detail && typeof detail === "object" && "message" in detail) {
        const d = detail as { message: string; causes?: CauseErreur[]; detail?: string };
        message = d.message;
        if (d.causes?.length) explication = { causes: d.causes, detail: d.detail ?? null };
      }
    } catch {
      // corps non JSON : message générique
    }
    if (!explication || explication.causes.length === 0) {
      const parStatut = explicationParStatut(reponse.status, chemin);
      if (parStatut) explication = { ...parStatut, detail: explication?.detail ?? parStatut.detail };
    }
    // Session expirée ou fermée ailleurs : le portail repasse à l'écran de connexion.
    if (reponse.status === 401) window.dispatchEvent(new Event("estran:session"));
    throw retenir(new ErreurApi(message, reponse.status, explication));
  }
  return (await reponse.json()) as T;
}

export type Session = { authentification: boolean; configure: boolean; connecte: boolean };

export type DemandeApprobation = {
  id: string;
  agent: string;
  projet: string;
  carte: string;
  titre_carte: string;
  nature: string;
  outil: string | null;
  parametres: Record<string, unknown>;
  categories: string[];
  raison: string;
  cout_estime: number | null;
  consequences: string;
  cree_le: string | null;
  expiration: string | null;
};

export type EntreeBible = {
  id: string;
  projet: string;
  nature: "decision" | "action" | "note";
  date: string | null;
  carte: string | null;
  boucle: string | null;
  enonce: string;
  alternatives: string[];
  justification: string;
  auteur: string;
  statut: "active" | "remplacee" | "annulee";
  remplacee_par: string | null;
  cible: string | null;
  details: Record<string, unknown>;
};

export type Bible = {
  agents: string[];
  agent: string | null;
  projets: string[];
  projet: string | null;
  entrees: EntreeBible[];
};

export type Souvenir = {
  id: string;
  etage: "projet" | "transprojet" | "archive";
  /** « lecon » : leçon opérationnelle, sans décroissance avec l'âge (ADR 0088). */
  nature: "fait" | "lecon";
  projet: string | null;
  contenu: string;
  confiance: number;
  usages: number;
  statut: string;
  cree_le: string | null;
  modifie_le: string | null;
  /** Origine : boucle, carte, et citations vérifiées du propriétaire (ADR 0095). */
  sources?: { type: string; id?: string; texte?: string }[];
};

/** Proposition du curateur en attente, ou écartée faute de preuve (ADR 0095). */
export type DemandeValidation = {
  id: string;
  motif: string;
  statut: "en_attente" | "acceptee" | "rejetee";
  projet: string | null;
  souvenir: string | null;
  concernees: string[];
  boucle: string | null;
  reponse: string | null;
  cree_le: string | null;
  destination: string;
  contenu: string;
  confiance: number;
  justification: string;
  preuves: string[];
  preuves_introuvables: string[];
};

export type FichierConfig = {
  nom: string;
  titre: string;
  description: string;
  fichier: string;
  existe: boolean;
  a_chaud: boolean;
};

export type ErreurConfig = { chemin: (string | number)[]; message: string };

export type DescriptionConfig = FichierConfig & {
  schema: import("./composants/FormulaireSchema").Schema;
  valeur: Record<string, unknown>;
  aides: Record<string, string>;
  erreurs: ErreurConfig[];
};

export type SourceRag = { agent: string; nom: string; type: string; cible: string; intervalle_minutes: number };

export type Competence = {
  id: string;
  nom: string;
  version: number;
  description: string;
  contenu: string;
  agent: string | null;
  partagee: boolean;
  statut: string;
  origine: string;
  modifie_le: string | null;
};

/** Envoie une erreur de l'interface au journal du cœur (au mieux, sans jamais lever). */
let signalees: number[] = [];

export function signalerErreurInterface(erreur: { message: string; page: string; pile?: string }): void {
  // Avertissement bénin du navigateur, pas une panne.
  if (erreur.message.includes("ResizeObserver loop")) return;
  const maintenant = Date.now();
  signalees = signalees.filter((t) => maintenant - t < 60_000);
  if (signalees.length >= 10) return; // au plus 10 par minute
  signalees.push(maintenant);
  void fetch("/api/erreurs-interface", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Estran": "1" },
    body: JSON.stringify(erreur),
    keepalive: true,
  }).catch(() => undefined);
}

/** Jeton d'API d'un programme client (ADR 0096) ; la valeur n'est rendue qu'à la création. */
export type JetonApi = {
  id: string;
  nom: string;
  agent: string;
  projet: string;
  debut: string;
  cree_le: string;
  derniere_utilisation: string | null;
};

export const api = {
  session: () => requete<Session>("/api/session"),
  connecter: (mot_de_passe: string) =>
    requete<{ connecte: boolean }>("/api/session", { method: "POST", body: JSON.stringify({ mot_de_passe }) }),
  configurerAcces: (mot_de_passe: string) =>
    requete<{ connecte: boolean }>("/api/session/configurer", {
      method: "POST",
      body: JSON.stringify({ mot_de_passe }),
    }),
  deconnecter: () => requete<{ connecte: boolean }>("/api/session", { method: "DELETE" }),
  clesAcces: () =>
    requete<{ cles: { id: string; nom: string; cree_le: string; derniere_utilisation: string | null }[] }>(
      "/api/session/cles",
    ),
  optionsInscriptionCle: () => requete<any>("/api/session/cles/options", { method: "POST" }),
  inscrireCle: (nom: string, reponse: unknown) =>
    requete<unknown>("/api/session/cles", { method: "POST", body: JSON.stringify({ nom, reponse }) }),
  jetonsApi: () => requete<{ jetons: JetonApi[] }>("/api/jetons-api"),
  creerJetonApi: (jeton: { nom: string; agent: string; projet: string }) =>
    requete<{ jeton: JetonApi; valeur: string }>("/api/jetons-api", { method: "POST", body: JSON.stringify(jeton) }),
  retirerJetonApi: (id: string) => requete<unknown>(`/api/jetons-api/${encodeURIComponent(id)}`, { method: "DELETE" }),
  retirerCle: (id: string) => requete<unknown>(`/api/session/cles/${encodeURIComponent(id)}`, { method: "DELETE" }),
  optionsConnexionCle: () => requete<any>("/api/session/cle/options", { method: "POST" }),
  connecterCle: (reponse: unknown) =>
    requete<{ connecte: boolean }>("/api/session/cle", { method: "POST", body: JSON.stringify({ reponse }) }),
  etat: () => requete<Etat>("/api/etat"),
  kanban: (agent: string) => requete<Kanban>(`/api/agents/${encodeURIComponent(agent)}/kanban`),
  creerCarte: (
    agent: string,
    carte: {
      projet: string;
      titre: string;
      description: string;
      priorite: number;
      criteres: string[];
      echeance?: string | null;
      niveau?: string | null;
      budget?: number | null;
      mode_validation?: string | null;
      sources?: string[];
    },
  ) =>
    requete<Carte>(`/api/agents/${encodeURIComponent(agent)}/cartes`, {
      method: "POST",
      body: JSON.stringify(carte),
    }),
  transitionner: (agent: string, id: string, vers: string, motif?: string) =>
    requete<Carte>(
      `/api/agents/${encodeURIComponent(agent)}/cartes/${encodeURIComponent(id)}/transition`,
      { method: "POST", body: JSON.stringify({ vers, motif: motif || null }) },
    ),
  commander: (agent: string, action: "suspendre" | "reprendre" | "message", texte?: string) =>
    requete<{ transmise: boolean }>(`/api/agents/${encodeURIComponent(agent)}/commandes`, {
      method: "POST",
      body: JSON.stringify({ action, texte }),
    }),
  journal: (filtres: { agent?: string; statut?: string; limite?: number }) => {
    const params = new URLSearchParams();
    if (filtres.agent) params.set("agent", filtres.agent);
    if (filtres.statut) params.set("statut", filtres.statut);
    params.set("limite", String(filtres.limite ?? 200));
    return requete<{ spans: Span[] }>(`/api/journal?${params}`);
  },
  sauvegardes: () =>
    requete<{ disponible: boolean; points: PointSauvegarde[]; echec: EchecSauvegarde | null }>(
      "/api/sauvegardes",
    ),
  autoriserEmpreintes: (empreintes: string[], motif: string) =>
    requete<{ ajoutees: number }>("/api/sauvegardes/autoriser", {
      method: "POST",
      body: JSON.stringify({ empreintes, motif }),
    }),
  creerPoint: (nom: string) =>
    requete<{ etiquette: string; resume: string }>("/api/sauvegardes", {
      method: "POST",
      body: JSON.stringify({ nom }),
    }),
  comparerPoints: (avant: string, apres: string) =>
    requete<{ changements: { type: string; chemin: string }[] }>(
      `/api/sauvegardes/comparer?${new URLSearchParams({ avant, apres })}`,
    ),
  depot: () => requete<EtatDepot>("/api/depot"),
  relierDepot: (liaison: { url: string; jeton?: string; frequence: string; chiffrement: boolean }) =>
    requete<{ phrase: string | null; depot_github: string | null }>("/api/depot", {
      method: "PUT",
      body: JSON.stringify(liaison),
    }),
  delierDepot: () => requete<{ relie: boolean }>("/api/depot", { method: "DELETE" }),
  synchroniserDepot: () =>
    requete<{ references: number; objets_lfs: number; chiffre: boolean; deja_a_jour: boolean }>(
      "/api/depot/synchroniser",
      { method: "POST" },
    ),
  phraseRecuperation: () =>
    requete<{ phrase: string; empreinte: string }>("/api/depot/cle", { method: "POST" }),
  alertes: () => requete<Alertes>("/api/alertes"),
  acquitter: (id: string) =>
    requete<Alerte>(`/api/alertes/${encodeURIComponent(id)}/acquitter`, { method: "POST" }),
  machine: (minutes: number) => requete<Machine>(`/api/machine?minutes=${minutes}`),
  couts: (jours: number) => requete<Couts>(`/api/couts?jours=${jours}`),
  planification: () =>
    requete<{ disponible: boolean; declencheurs: Declencheur[] }>("/api/planification"),
  declencher: (nom: string) =>
    requete<{ entree: string }>(`/api/planification/${encodeURIComponent(nom)}/declencher`, {
      method: "POST",
      body: JSON.stringify({}),
    }),
  propositions: () => requete<{ propositions: Proposition[] }>("/api/propositions"),
  menu: () => requete<Menu>("/api/menu"),
  vueCarte: (f: FiltresVue) => requete<CarteComposants>(`/api/vues/carte?${parametresVue(f)}`),
  chronologie: (f: FiltresVue) => requete<Chronologie>(`/api/vues/chronologie?${parametresVue(f)}`),
  trace: (id: string) => requete<Trace>(`/api/traces/${encodeURIComponent(id)}`),
  vueContexte: (f: FiltresVue) => requete<VueContexte>(`/api/vues/contexte?${parametresVue(f)}`),
  vueRoutage: (f: FiltresVue) => requete<VueRoutage>(`/api/vues/routage?${parametresVue(f)}`),
  vueRag: (f: FiltresVue) => requete<VueRag>(`/api/vues/rag?${parametresVue(f)}`),
  configuration: () => requete<{ dossier: string; fichiers: FichierConfig[] }>("/api/configuration"),
  lireConfiguration: (nom: string) => requete<DescriptionConfig>(`/api/configuration/${encodeURIComponent(nom)}`),
  validerConfiguration: (nom: string, valeur: Record<string, unknown>) =>
    requete<{ erreurs: ErreurConfig[] }>(`/api/configuration/${encodeURIComponent(nom)}/valider`, {
      method: "POST",
      body: JSON.stringify({ valeur }),
    }),
  enregistrerConfiguration: (nom: string, valeur: Record<string, unknown>) =>
    requete<{ redemarrage_requis: boolean }>(`/api/configuration/${encodeURIComponent(nom)}`, {
      method: "PUT",
      body: JSON.stringify({ valeur }),
    }),
  approbations: () => requete<{ demandes: DemandeApprobation[] }>("/api/approbations"),
  repondreApprobation: (
    id: string,
    reponse: "approuvee" | "refusee" | "modifiee" | "repondue",
    commentaire = "",
  ) =>
    requete<{ agent_reveille: boolean }>(`/api/approbations/${encodeURIComponent(id)}`, {
      method: "POST",
      body: JSON.stringify({ reponse, commentaire }),
    }),
  bible: (p: { agent?: string; projet?: string; nature?: string; q?: string; toutes?: boolean }) => {
    const params = new URLSearchParams();
    for (const [cle, valeur] of Object.entries(p)) if (valeur) params.set(cle, String(valeur));
    return requete<Bible>(`/api/bible?${params}`);
  },
  memoire: (agent: string) =>
    requete<{ souvenirs: Souvenir[] }>(`/api/agents/${encodeURIComponent(agent)}/memoire`),
  supprimerSouvenir: (agent: string, id: string) =>
    requete<unknown>(`/api/agents/${encodeURIComponent(agent)}/memoire/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  validationsMemoire: (agent: string) =>
    requete<{ en_attente: DemandeValidation[]; rejets_preuve: DemandeValidation[] }>(
      `/api/agents/${encodeURIComponent(agent)}/memoire/validations`,
    ),
  deciderValidation: (agent: string, id: string, decision: "accepter" | "rejeter") =>
    requete<DemandeValidation>(
      `/api/agents/${encodeURIComponent(agent)}/memoire/validations/${encodeURIComponent(id)}`,
      { method: "POST", body: JSON.stringify({ decision }) },
    ),
  sourcesRag: () => requete<{ sources: SourceRag[] }>("/api/rag/sources"),
  retirerSource: (agent: string, nom: string) =>
    requete<{ portions_retirees: number }>(
      `/api/agents/${encodeURIComponent(agent)}/rag/sources/${encodeURIComponent(nom)}`,
      { method: "DELETE" },
    ),
  competences: () => requete<{ competences: Competence[] }>("/api/competences"),
  supprimerAgent: (agent: string) =>
    requete<{ corbeille: string }>(`/api/agents/${encodeURIComponent(agent)}`, { method: "DELETE" }),
  suspendreAgent: (agent: string, suspendu: boolean) =>
    requete<unknown>(`/api/agents/${encodeURIComponent(agent)}/suspension`, {
      method: "PUT",
      body: JSON.stringify({ suspendu, motif: suspendu ? "Suspendu depuis l'interface." : undefined }),
    }),
  essaiRag: (agent: string, requete_: string) =>
    requete<EssaiRag>("/api/rag/essai", { method: "POST", body: JSON.stringify({ agent, requete: requete_ }) }),
  vueMemoire: (f: FiltresVue) => requete<VueMemoire>(`/api/vues/memoire?${parametresVue(f)}`),
  vueKanban: (f: FiltresVue) => requete<VueKanban>(`/api/vues/kanban?${parametresVue(f)}`),
  vueInterAgents: (f: FiltresVue) => requete<VueInterAgents>(`/api/vues/inter-agents?${parametresVue(f)}`),
  detailCarte: (agent: string, carte: string) =>
    requete<DetailCarte>(
      `/api/agents/${encodeURIComponent(agent)}/cartes/${encodeURIComponent(carte)}/detail`,
    ),
  fichierCarte: (agent: string, carte: string, chemin: string) =>
    requete<FichierCarte>(
      `/api/agents/${encodeURIComponent(agent)}/cartes/${encodeURIComponent(carte)}/fichier?chemin=${encodeURIComponent(chemin)}`,
    ),
  /** Adresse du fichier lui-même : image en ligne, tout autre type téléchargé (ADR 0084). */
  fichierCarteBrut: (agent: string, carte: string, chemin: string) =>
    `/api/agents/${encodeURIComponent(agent)}/cartes/${encodeURIComponent(carte)}/fichier/brut?chemin=${encodeURIComponent(chemin)}`,
  /** Ouvre un fichier produit sur la machine d'Estran : application associée ou explorateur. */
  ouvrirFichierCarte: (agent: string, carte: string, chemin: string, mode: "application" | "dossier") =>
    requete<{ ouvert: string; mode: string }>(
      `/api/agents/${encodeURIComponent(agent)}/cartes/${encodeURIComponent(carte)}/fichier/ouvrir`,
      { method: "POST", body: JSON.stringify({ chemin, mode }) },
    ),
  recus: (agent: string, carte: string) =>
    requete<{ recus: RecuBoucle[] }>(
      `/api/agents/${encodeURIComponent(agent)}/cartes/${encodeURIComponent(carte)}/recus`,
    ),
  interface: () => requete<{ config: ConfigInterface; themes: Theme[] }>("/api/interface"),
  enregistrerInterface: (config: ConfigInterface) =>
    requete<{ config: ConfigInterface }>("/api/interface", {
      method: "PUT",
      body: JSON.stringify(config),
    }),
};

// --- Assistant de premier lancement (ADR 0043) -------------------------------------------

export type StatutEtape = "a_faire" | "faite" | "passee";

export type EtapeAssistant = {
  id: string;
  titre: string;
  statut: StatutEtape;
  passable: boolean;
  le: string | null;
};

export type EtatAssistant = {
  disponible: boolean;
  reseau: boolean;
  invitation_requise: boolean;
  compte_configure: boolean;
  authentification: boolean;
  termine: boolean;
  etapes: EtapeAssistant[];
  courante?: string | null;
  passees: string[];
  restauree?: boolean;
  reseau_ferme?: boolean;
};

export type Verification = {
  ok: boolean;
  message: string;
  aide: string[];
  details: Record<string, unknown>;
  /** Causes possibles d'un échec, chacune avec sa résolution (ADR 0053). */
  causes?: CauseErreur[];
  detail_technique?: string;
};

export type InfoMachine = {
  machine: {
    systeme: string;
    systeme_libelle: string;
    version_systeme: string;
    architecture: string;
    processeur: string;
    coeurs_physiques: number | null;
    coeurs_logiques: number | null;
    ram_go: number;
    gpus: { nom: string; memoire_go: number | null; type: string }[];
    adresses: string[];
    ecran: boolean;
    nom_hote: string;
  };
  proposition: {
    profil: string;
    libelle: string;
    agents_conseilles: string;
    raisons: string[];
    limites: string[];
    modele_local_possible: boolean;
  };
  profil_actuel: string;
  profils: { id: string; libelle: string; agents_conseilles: string }[];
};

export type FournisseurModeles = {
  id: string;
  libelle: string;
  aide: string;
  page_cle: string | null;
  secret: string | null;
  configure: boolean;
  modeles: { nom: string; identifiant: string; point_acces: string | null; gratuit: boolean }[];
};

export type ModeleLocalPropose = {
  identifiant: string;
  libelle: string;
  parametres: number;
  actifs: number | null;
  taille_go: number;
  memoire_go: number;
  fenetre: number;
  usage: string;
  licence: string;
  capacites: string[];
  niveaux: string[];
  materiel: "gpu" | "unifiee" | "cpu";
  tient: boolean;
  vitesse_tps: number;
  vitesse: "rapide" | "correcte" | "lente" | "trop_lente";
  vitesse_libelle: string;
  conseille: boolean;
  plus_petit: boolean;
  raison: string;
  installe: boolean;
  dans_registre: boolean;
  utilisable: boolean;
  nom_registre: string;
  commande: string;
  telechargement: { etat: "en_cours" | "fini" | "echec"; statut: string; pourcent: number | null; message: string | null } | null;
};

export type ModelesLocaux = {
  machine: { ram_go: number; memoire_disponible_go: number; gpus: string[] };
  modeles: ModeleLocalPropose[];
  serveurs: { nom: string; point_acces: string; modeles: string[] }[];
  point_acces: string;
  installation: { lien: string; etapes: string[] };
};

export type InfoVerrou = {
  agent: string;
  machine?: { id: string; nom: string };
  machine_nom?: string;
};

export type ActionExterne = {
  agent: string;
  id: string;
  outil: string;
  statut: string;
  boucle_id: string;
};

export type AnalyseImport = {
  point: string;
  cree_le: string;
  version_estran: string;
  format_compatible: boolean;
  machine_origine: Record<string, string>;
  agents: string[];
  secrets: { nom: string; fichiers: string[]; present: boolean }[];
  chemins: { ancien: string; occurrences: string[]; proposition: string | null }[];
  verrous_actifs: InfoVerrou[];
  verrous_perimes: InfoVerrou[];
};

export type RapportImport = {
  agents: string[];
  secrets_enregistres: string[];
  fichiers_config_modifies: string[];
  projets_modifies: number;
  verrous_repris: string[];
  remarques: string[];
  actions_a_verifier: ActionExterne[];
};

function poster<T>(chemin: string, corps?: unknown, methode = "POST"): Promise<T> {
  return requete<T>(chemin, { method: methode, body: JSON.stringify(corps ?? {}) });
}

export const assistant = {
  etat: () => requete<EtatAssistant>("/api/assistant"),
  code: (code: string) => poster<{ invite: boolean }>("/api/assistant/code", { code }),
  marquer: (etape: string, statut: StatutEtape) =>
    poster<EtatAssistant>(`/api/assistant/etapes/${encodeURIComponent(etape)}`, { statut }, "PUT"),
  terminer: () => poster<EtatAssistant>("/api/assistant/terminer"),
  reprendre: () => poster<EtatAssistant>("/api/assistant/reprendre"),
  langue: (langue: string) => poster<{ langue: string }>("/api/assistant/langue", { langue }),
  machine: () => requete<InfoMachine>("/api/assistant/machine"),
  profil: (profil: string) => poster<{ profil: string }>("/api/assistant/profil", { profil }, "PUT"),
  modeles: () =>
    requete<{ fournisseurs: FournisseurModeles[]; utilisables: string[]; coffre: string }>(
      "/api/assistant/modeles",
    ),
  verifierCle: (fournisseur: string, cle: string) =>
    poster<Verification>("/api/assistant/modeles/cle", { fournisseur, cle }),
  oublierCle: (fournisseur: string) =>
    requete<{ oublie: string }>(`/api/assistant/modeles/${encodeURIComponent(fournisseur)}`, {
      method: "DELETE",
    }),
  verifierLocal: (nom: string, point_acces: string, identifiant: string) =>
    poster<Verification>("/api/assistant/modeles/local", { nom, point_acces, identifiant }),
  modelesLocaux: () => requete<ModelesLocaux>("/api/assistant/modeles/locaux"),
  ajouterModeleLocal: (identifiant: string, point_acces: string) =>
    poster<Verification>("/api/assistant/modeles/locaux", { identifiant, point_acces }),
  telechargerModeleLocal: (identifiant: string, point_acces: string) =>
    poster<NonNullable<ModeleLocalPropose["telechargement"]>>("/api/assistant/modeles/locaux/telecharger", {
      identifiant,
      point_acces,
    }),
  affecter: () =>
    poster<{ niveaux: Record<string, string[]>; roles: Record<string, string> }>(
      "/api/assistant/modeles/affecter",
    ),
  agents: () => requete<{ agents: string[] }>("/api/assistant/agents"),
  creerAgent: (nom: string, titre: string, description: string) =>
    poster<{ nom: string; profil_existant: boolean }>("/api/assistant/agents", { nom, titre, description }),
  verifierTelegram: (jeton: string) => poster<Verification>("/api/assistant/telegram/verifier", { jeton }),
  chercherTelegram: () => poster<Verification>("/api/assistant/telegram/chercher"),
  activerTelegram: (utilisateurs: number[]) =>
    poster<{ actif: boolean }>("/api/assistant/telegram", { utilisateurs }, "PUT"),
  verifierSource: (chemin: string) => poster<Verification>("/api/assistant/source/verifier", { chemin }),
  ajouterSource: (agent: string, chemin: string) =>
    poster<{ nom: string; cible: string }>("/api/assistant/source", { agent, chemin }),
  indexation: () => requete<{ etat: string; message?: string }>("/api/assistant/indexation"),
  recuperer: (source: string, jeton: string, phrase: string) =>
    poster<{
      phrase_requise: boolean;
      bilan?: { references: number; objets_lfs: number; chiffre: boolean };
      analyse?: AnalyseImport;
    }>("/api/assistant/restauration/recuperer", {
      source,
      jeton: jeton || null,
      phrase: phrase || null,
    }),
  importer: (reassociations: Record<string, string>, secrets: Record<string, string>, reprendre_verrous: boolean) =>
    poster<RapportImport>("/api/assistant/restauration/importer", {
      reassociations,
      secrets,
      reprendre_verrous,
    }),
};

export const LIBELLES_ETATS_AGENT: Record<string, string> = {
  demarrage: "Démarrage",
  actif: "Actif",
  inactif: "En attente de travail",
  suspendu: "Suspendu",
  arret: "Arrêt en cours",
  redemarrage: "Redémarrage",
  arrete: "Arrêté",
  inconnu: "Inconnu",
};

export const LIBELLES_ETATS_CARTE: Record<string, string> = {
  a_faire: "À faire",
  en_cours: "En cours",
  en_attente_approbation: "En attente d'approbation",
  en_validation: "En validation",
  termine: "Terminé",
  bloque: "Bloqué",
  annule: "Annulé",
};

const formatDate = new Intl.DateTimeFormat("fr-FR", { dateStyle: "short", timeStyle: "medium" });

export function dateLisible(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : formatDate.format(date);
}

export const LIBELLES_GRAVITE: Record<string, string> = {
  critique: "Critique",
  avertissement: "Avertissement",
  info: "Information",
};

export const CLASSES_GRAVITE: Record<string, string> = {
  critique: "erreur",
  avertissement: "alerte",
  info: "info",
};

const formatJour = new Intl.DateTimeFormat("fr-FR", { day: "2-digit", month: "2-digit" });
const formatHeure = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" });

/** « 09/12 » pour une date AAAA-MM-JJ (sans décalage de fuseau). */
export function jourCourt(jour: string): string {
  const [a = 1970, m = 1, j = 1] = jour.split("-").map(Number);
  return formatJour.format(new Date(a, m - 1, j));
}

export function heureCourte(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : formatHeure.format(date);
}

export function montant(v: number): string {
  return v.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: v < 1 ? 4 : 2 });
}

// --- Demandes en langage courant (ADR 0059) ------------------------------------------------

export type CandidatRepartition = {
  nom: string;
  titre: string;
  role: string;
  description: string;
  competences: string[];
  projets: string[];
  etat: string;
};

export type PropositionRepartition = {
  agent: string;
  /** mention, impose, unique, modele, mots_cles ou defaut. */
  decideur: string;
  motif: string;
  confiance: number;
  carte: { projet: string; titre: string; description: string; priorite: number; criteres: string[] };
  candidats: CandidatRepartition[];
  modele: string | null;
  cout: number;
};

export type ActionProposee = {
  action: string;
  parametres: Record<string, unknown>;
  description: string;
  sensible?: boolean;
  /** Raison pour laquelle l'action échouerait ; absente si elle est faisable. */
  erreur?: string;
};

export type ReponseDemande = {
  reponse: string;
  proposition: PropositionRepartition | null;
  actions: ActionProposee[];
  modele: string | null;
};

export type ResultatAction = { action: string; ok: boolean; message: string };

export const apiDemandes = {
  demander: (texte: string) =>
    requete<ReponseDemande>("/api/demandes", { method: "POST", body: JSON.stringify({ texte }) }),
  executer: (actions: { action: string; parametres: Record<string, unknown> }[]) =>
    requete<{ resultats: ResultatAction[] }>("/api/demandes/executer", {
      method: "POST",
      body: JSON.stringify({ actions }),
    }),
  proposer: (texte: string, agent?: string) =>
    requete<PropositionRepartition>("/api/demandes/proposer", {
      method: "POST",
      body: JSON.stringify({ texte, agent: agent ?? null }),
    }),
};

// --- Tâches planifiées : définitions et écriture (ADR 0072) -------------------------------

export type ModeleCarteTache = {
  projet: string;
  titre: string;
  description?: string;
  priorite?: number;
  echeance?: string | null;
  criteres?: string[];
  [autre: string]: unknown;
};

export type DefinitionTache = {
  type: string;
  agent: string;
  carte: ModeleCarteTache;
  actif?: boolean;
  description?: string;
  cron?: string | null;
  fuseau?: string | null;
  intervalle?: string | null;
  [autre: string]: unknown;
};

const cheminTache = (nom: string) => `/api/planification/declencheurs/${encodeURIComponent(nom)}`;

export const apiTaches = {
  definitions: () =>
    requete<{ fichier: string; declencheurs: Record<string, DefinitionTache> }>("/api/planification/declencheurs"),
  creer: (nom: string, declencheur: DefinitionTache) =>
    requete<{ nom: string }>("/api/planification/declencheurs", {
      method: "POST",
      body: JSON.stringify({ nom, declencheur }),
    }),
  modifier: (nom: string, declencheur: DefinitionTache) =>
    requete<{ nom: string }>(cheminTache(nom), { method: "PUT", body: JSON.stringify(declencheur) }),
  activer: (nom: string, actif: boolean) =>
    requete<{ nom: string }>(`${cheminTache(nom)}/actif`, { method: "PUT", body: JSON.stringify({ actif }) }),
  supprimer: (nom: string) => requete<{ supprime: boolean }>(cheminTache(nom), { method: "DELETE" }),
};

// --- Dialogue vocal (ADR 0074) --------------------------------------------------------------

export const apiVoix = {
  reglages: () => requete<ReglagesVoix & { transcription: boolean; aide: string }>("/api/voix"),
  transcrire: (wav: Blob) =>
    requete<{ texte: string }>("/api/voix/transcrire", {
      method: "POST",
      body: wav,
      headers: { "Content-Type": "audio/wav" },
    }),
};

// --- Conversations de l'accueil (ADR 0078) --------------------------------------------------

export type ResumeConversation = {
  id: string;
  titre: string;
  origine: "demande" | "planification" | "carte" | string;
  archivee: boolean;
  cree_le: string;
  modifie_le: string;
  etat: string | null;
  libelle_etat: string | null;
  accords_attendus: number;
  taches: number;
};

/** Demande d'approbation telle que la relit le suivi d'une tâche ; ``reponse`` vide si en attente. */
export type ApprobationTache = {
  id: string;
  nature: string;
  outil: string | null;
  parametres: Record<string, unknown> | null;
  categories: string[] | null;
  raison: string;
  consequences: string;
  cout_estime: number | null;
  cree_le: string | null;
  expiration: string | null;
  reponse: string | null;
  commentaire: string | null;
  repondu_le: string | null;
};

export type SuiviTache = {
  introuvable?: boolean;
  carte: Carte;
  libelle_etat: string;
  en_cours: boolean;
  boucles: { debut: string | null; fin: string | null; statut: string }[];
  actions: { outil: string; statut: string; date: string | null }[];
  nb_actions: number;
  fichiers: { chemin: string; operation: string; date: string | null }[];
  notifications: { texte: string; statut: string; date: string | null }[];
  approbations: ApprobationTache[];
  livrable: string;
  /** Plan coché et mémo de l'agent, tenus avec l'outil plan (ADR 0087). */
  plan?: PlanTache | null;
};

export type EtapePlan = { titre: string; statut: "a_faire" | "en_cours" | "fait" };
export type PlanTache = { etapes: EtapePlan[]; memo: string };

export type EchangeConversation = {
  id: string;
  rang: number;
  auteur: "proprietaire" | "estran";
  nature: "texte" | "reponse" | "tache" | "transmis" | "bilan";
  texte: string;
  donnees: {
    actions?: ActionProposee[];
    faites?: boolean;
    erreur?: boolean;
    resultats?: ResultatAction[];
    titre?: string;
    origine?: string;
    decideur?: string;
    motif?: string;
    candidats?: string[];
    remplace?: { agent: string; carte: string };
    agent?: string | null;
    [autre: string]: unknown;
  };
  agent: string | null;
  carte: string | null;
  cree_le: string;
  tache?: SuiviTache;
};

export type DetailConversation = {
  conversation: Omit<ResumeConversation, "etat" | "libelle_etat" | "accords_attendus" | "taches">;
  echanges: EchangeConversation[];
};

const cheminConversation = (id: string) => `/api/conversations/${encodeURIComponent(id)}`;

/** Prévient la barre latérale qu'une conversation a changé (nouvelle, renommée, archivée). */
export function signalerConversations(): void {
  window.dispatchEvent(new Event("estran:conversations"));
}

export const apiConversations = {
  lister: (recherche = "", limite = 30, archivees = false) =>
    requete<{ conversations: ResumeConversation[] }>(
      `/api/conversations?${new URLSearchParams({ recherche, limite: String(limite), archivees: String(archivees) })}`,
    ),
  ouvrir: (texte: string, agent?: string | null) =>
    requete<DetailConversation>("/api/conversations", {
      method: "POST",
      body: JSON.stringify({ texte, agent: agent ?? null }),
    }),
  lire: (id: string) => requete<DetailConversation>(cheminConversation(id)),
  envoyer: (id: string, texte: string, agent?: string | null) =>
    requete<DetailConversation>(`${cheminConversation(id)}/messages`, {
      method: "POST",
      body: JSON.stringify({ texte, agent: agent ?? null }),
    }),
  faireActions: (id: string, echange: string, actions: { action: string; parametres: Record<string, unknown> }[]) =>
    requete<DetailConversation>(`${cheminConversation(id)}/actions`, {
      method: "POST",
      body: JSON.stringify({ echange, actions }),
    }),
  changerAgent: (id: string, echange: string, agent: string) =>
    requete<DetailConversation>(`${cheminConversation(id)}/taches/${encodeURIComponent(echange)}/agent`, {
      method: "POST",
      body: JSON.stringify({ agent }),
    }),
  modifier: (id: string, modification: { titre?: string; archivee?: boolean }) =>
    requete<DetailConversation>(cheminConversation(id), { method: "PATCH", body: JSON.stringify(modification) }),
  deCarte: (agent: string, carte: string) =>
    requete<{ id: string }>(`/api/conversations/de-carte/${encodeURIComponent(agent)}/${encodeURIComponent(carte)}`),
};
// --- Emplacement des données (ADR 0077) ------------------------------------------------------

export type ResultatDeplacement = {
  ok: boolean;
  source: string;
  cible: string;
  message: string;
  octets: number;
  fichiers: number;
  duree_s: number;
  le: string;
  restes: string[];
};

export type EtatEmplacement = {
  dossier: string;
  defaut: string;
  choisi: boolean;
  systeme: string;
  taille_octets: number;
  fichiers: number;
  libre_octets: number | null;
  modifiable: boolean;
  raison: string | null;
  demande: { source: string; cible: string; le: string } | null;
  dernier: ResultatDeplacement | null;
  /** automatique : l'application de bureau relance Estran ; service : le service le relance ;
   * manuel : il faut relancer Estran soi-même. */
  redemarrage: "automatique" | "service" | "manuel";
  propositions: { chemin: string; libelle: string; libre_octets: number }[];
};

export type VerificationEmplacement = {
  ok: boolean;
  cible: string;
  erreurs: string[];
  avertissements: string[];
  taille_octets: number;
  libre_octets: number | null;
};

export const emplacement = {
  etat: () => requete<EtatEmplacement>("/api/emplacement"),
  verifier: (chemin: string) => poster<VerificationEmplacement>("/api/emplacement/verifier", { chemin }),
  deplacer: (chemin: string) =>
    poster<{ demande: { cible: string }; redemarrage: EtatEmplacement["redemarrage"] }>(
      "/api/emplacement/deplacer",
      { chemin },
    ),
  annuler: () => requete<{ annulee: boolean }>("/api/emplacement/demande", { method: "DELETE" }),
  ouvrir: () => poster<{ ouvert: string }>("/api/emplacement/ouvrir"),
};

/** Taille lisible : « 1,4 Go ». */
export function taille(octets: number | null | undefined): string {
  if (octets === null || octets === undefined) return "inconnue";
  const unites = ["octets", "Ko", "Mo", "Go", "To"];
  let v = octets;
  let i = 0;
  while (v >= 1024 && i < unites.length - 1) {
    v /= 1024;
    i += 1;
  }
  return i === 0 ? `${v} octets` : `${v.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} ${unites[i]}`;
}

// --- Accès depuis le téléphone (Tailscale, ADR 0097) ------------------------------------------

export type EtapeTelephone = { id: "installer" | "connecter" | "https" | "securite" | "publier"; fait: boolean };

export type EtatTelephone = {
  tailscale: {
    etat: "absent" | "injoignable" | "connexion" | "arrete" | "actif";
    installe: boolean;
    nom: string | null;
    adresses: string[];
    https: boolean;
    tailnet: string | null;
    lien_connexion: string | null;
    detail: string | null;
  };
  publication: {
    active: boolean;
    nom?: string;
    url?: string;
    port?: number;
    depuis?: string;
    funnel?: boolean;
    occupee?: boolean;
    a_jour?: boolean;
    cible_actuelle?: string | null;
  };
  securite: { pret: boolean; raison: string | null };
  comptes: string[];
  etapes: EtapeTelephone[];
  liens: { telechargement: string; admin_dns: string };
  depuis_la_machine: boolean;
};

export const telephone = {
  etat: () => requete<EtatTelephone>("/api/telephone"),
  connecter: () => poster<{ lien: string | null }>("/api/telephone/connexion"),
  publier: () => poster<{ url: string; nom: string }>("/api/telephone/publication"),
  retirer: () =>
    requete<{ retiree: boolean; laissee: boolean }>("/api/telephone/publication", { method: "DELETE" }),
};
