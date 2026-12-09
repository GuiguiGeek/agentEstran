// Titres des vues d'observation, hors du module chargé à la demande : l'en-tête de page et le
// titre du document (RGAA 8.6) en ont besoin avant le chargement.

export const TITRES_VUES: { id: string; titre: string }[] = [
  { id: "composants", titre: "Carte des composants" },
  { id: "chronologie", titre: "Chronologie" },
  { id: "contexte", titre: "Contexte" },
  { id: "routage", titre: "Routage" },
  { id: "memoire", titre: "Mémoire" },
  { id: "rag", titre: "RAG" },
  { id: "kanban", titre: "Flux du kanban" },
  { id: "inter-agents", titre: "Inter-agents" },
];

export function titreObservation(chemin: string): string {
  const [, , id = "composants"] = chemin.split("/");
  if (id === "trace") return "Détail d'une boucle";
  return TITRES_VUES.find((v) => v.id === id)?.titre ?? "Vue inconnue";
}
