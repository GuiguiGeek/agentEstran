// Client des routes /api/debogage/* (ADR 0054) : journaux de tous les processus, niveaux à
// chaud, fichiers de journaux et export.

import { requete } from "../../api";

export const NIVEAUX = ["TRACE", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] as const;
export type NomNiveau = (typeof NIVEAUX)[number];

/** Libellés courts affichés : WARN plutôt que WARNING, comme dans la plupart des outils. */
export const LIBELLES_NIVEAUX: Record<string, string> = {
  TRACE: "TRACE",
  DEBUG: "DEBUG",
  INFO: "INFO",
  WARNING: "WARN",
  ERROR: "ERROR",
  CRITICAL: "CRITICAL",
};

/** Classe de pastille : la couleur double toujours le texte (RGAA 3.1). */
export const CLASSES_NIVEAUX: Record<string, string> = {
  TRACE: "attenue",
  DEBUG: "attenue",
  INFO: "info",
  WARNING: "alerte",
  ERROR: "erreur",
  CRITICAL: "erreur",
};

export type Entree = {
  id: string;
  type: "journal" | "span";
  instant: string;
  niveau: number;
  nom_niveau: string;
  composant: string;
  processus: string | null;
  pid: number | null;
  agent: string | null;
  projet: string | null;
  carte: string | null;
  id_trace: string | null;
  id_span: string | null;
  statut?: string;
  duree_ms?: number | null;
  message: string;
  exception: string | null;
  source: string | null;
  attributs: Record<string, unknown>;
};

export type FiltresDebogage = {
  niveaux?: string[];
  composant?: string;
  processus?: string;
  agent?: string;
  carte?: string;
  trace?: string;
  texte?: string;
  minutes?: number;
  depuis?: string;
  jusqua?: string;
  spans?: boolean;
};

export type Resume = {
  par_niveau: Record<string, number>;
  composants: string[];
  processus: string[];
  agents: string[];
  modules_spans: string[];
  plus_ancienne: string | null;
};

export type Surcharge = { composant: string; niveau: string; expire_le: string | null };

export type EtatNiveaux = {
  niveaux_disponibles: string[];
  global: string;
  configuration: Record<string, string>;
  tiers: Record<string, string>;
  surcharges: Surcharge[];
  duree_surcharge_min: number;
};

export type FichierJournal = { nom: string; taille: number; modifie_le: string };
export type ContenuFichier = { nom: string; taille: number; tronque: boolean; lignes: string[] };

/** Paramètres de requête des filtres ; ``minutes`` devient ``depuis``. */
export function parametres(f: FiltresDebogage, extra: Record<string, string | undefined> = {}): URLSearchParams {
  const p = new URLSearchParams();
  if (f.niveaux && f.niveaux.length && f.niveaux.length < NIVEAUX.length) p.set("niveaux", f.niveaux.join(","));
  for (const cle of ["composant", "processus", "agent", "carte", "trace", "texte"] as const) {
    const v = f[cle]?.trim();
    if (v) p.set(cle, v);
  }
  if (f.depuis) p.set("depuis", new Date(f.depuis).toISOString());
  else if (f.minutes) p.set("depuis", new Date(Date.now() - f.minutes * 60_000).toISOString());
  if (f.jusqua) p.set("jusqua", new Date(f.jusqua).toISOString());
  if (f.spans) p.set("spans", "true");
  for (const [cle, v] of Object.entries(extra)) if (v) p.set(cle, v);
  return p;
}

export const debogage = {
  entrees: (f: FiltresDebogage, extra: { avant?: string; apres?: string; limite?: number } = {}) =>
    requete<{ entrees: Entree[]; complet: boolean }>(
      `/api/debogage/entrees?${parametres(f, {
        avant: extra.avant,
        apres: extra.apres,
        limite: String(extra.limite ?? 200),
      })}`,
    ),
  lienExport: (f: FiltresDebogage) => `/api/debogage/export?${parametres(f)}`,
  resume: (minutes: number) => requete<Resume>(`/api/debogage/resume?minutes=${minutes}`),
  niveaux: () => requete<EtatNiveaux>("/api/debogage/niveaux"),
  changerNiveau: (composant: string, niveau: string, duree_min: number | null) =>
    requete<EtatNiveaux>("/api/debogage/niveaux", {
      method: "PUT",
      body: JSON.stringify({ composant, niveau, duree_min }),
    }),
  retirerNiveau: (composant: string) =>
    requete<EtatNiveaux>(`/api/debogage/niveaux?composant=${encodeURIComponent(composant)}`, { method: "DELETE" }),
  fichiers: () => requete<{ fichiers: FichierJournal[] }>("/api/debogage/fichiers"),
  fichier: (nom: string, lignes: number, texte?: string) => {
    const p = new URLSearchParams({ lignes: String(lignes) });
    if (texte?.trim()) p.set("texte", texte.trim());
    return requete<ContenuFichier>(`/api/debogage/fichiers/${encodeURIComponent(nom)}?${p}`);
  },
};
