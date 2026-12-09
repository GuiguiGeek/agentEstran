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
  transitions: string[];
};

export type Kanban = {
  agent: string;
  etats: { id: string; libelle: string }[];
  projets: string[];
  cartes: Carte[];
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

export type ConfigInterface = {
  version_format: number;
  theme: string;
  langue: string;
  reglages: Reglages;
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

export type Theme = { id: string; nom: string; description: string; mode: string };

export class ErreurApi extends Error {
  constructor(
    message: string,
    readonly statut: number,
  ) {
    super(message);
  }
}

async function requete<T>(chemin: string, init?: RequestInit): Promise<T> {
  const reponse = await fetch(chemin, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(init?.method && init.method !== "GET" ? { "X-Estran": "1" } : {}),
      ...init?.headers,
    },
  });
  if (!reponse.ok) {
    let message = `Erreur ${reponse.status}`;
    try {
      const corps = (await reponse.json()) as { detail?: unknown };
      if (typeof corps.detail === "string") message = corps.detail;
      else if (Array.isArray(corps.detail)) message = "Données refusées : vérifiez le formulaire.";
    } catch {
      // corps non JSON : message générique
    }
    throw new ErreurApi(message, reponse.status);
  }
  return (await reponse.json()) as T;
}

export const api = {
  etat: () => requete<Etat>("/api/etat"),
  kanban: (agent: string) => requete<Kanban>(`/api/agents/${encodeURIComponent(agent)}/kanban`),
  creerCarte: (
    agent: string,
    carte: { projet: string; titre: string; description: string; priorite: number; criteres: string[] },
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
  sauvegardes: () => requete<{ disponible: boolean; points: PointSauvegarde[] }>("/api/sauvegardes"),
  creerPoint: (nom: string) =>
    requete<{ etiquette: string; resume: string }>("/api/sauvegardes", {
      method: "POST",
      body: JSON.stringify({ nom }),
    }),
  comparerPoints: (avant: string, apres: string) =>
    requete<{ changements: { type: string; chemin: string }[] }>(
      `/api/sauvegardes/comparer?${new URLSearchParams({ avant, apres })}`,
    ),
  interface: () => requete<{ config: ConfigInterface; themes: Theme[] }>("/api/interface"),
  enregistrerInterface: (config: ConfigInterface) =>
    requete<{ config: ConfigInterface }>("/api/interface", {
      method: "PUT",
      body: JSON.stringify(config),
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
