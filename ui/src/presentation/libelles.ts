// Libellés et aides en français courant, tirés des clés des fichiers de configuration quand
// aucune présentation propre ne les donne (refonte des formulaires, ADR 0063).

/** Mots des clés écrits sans accents dans les fichiers YAML. */
const MOTS: Record<string, string> = {
  acces: "accès",
  agees: "âgées",
  apres: "après",
  arret: "arrêt",
  attente: "attente",
  autorise: "autorisé",
  autorisees: "autorisées",
  autorises: "autorisés",
  bail: "bail",
  capacites: "capacités",
  categories: "catégories",
  chiffrement: "chiffrement",
  cle: "clé",
  consecutifs: "consécutifs",
  controle: "contrôle",
  controleur: "contrôleur",
  cout: "coût",
  couts: "coûts",
  criteres: "critères",
  decalage: "décalage",
  decisions: "décisions",
  declencheurs: "déclencheurs",
  defaut: "défaut",
  delai: "délai",
  delegation: "délégation",
  delegations: "délégations",
  demarrage: "démarrage",
  depot: "dépôt",
  discretes: "discrètes",
  duree: "durée",
  echantillonnage: "échantillonnage",
  echeance: "échéance",
  echecs: "échecs",
  ecrit: "écrit",
  ecriture: "écriture",
  elements: "éléments",
  entetes: "en-têtes",
  equipe: "équipe",
  etat: "état",
  etiquetage: "étiquetage",
  etiquettes: "étiquettes",
  exposes: "exposés",
  frequence: "fréquence",
  generaliste: "généraliste",
  gravite: "gravité",
  hote: "hôte",
  identifiant: "identifiant",
  injectees: "injectées",
  injection: "injection",
  interdits: "interdits",
  lettres: "lettres",
  memoire: "mémoire",
  mecanisme: "mécanisme",
  modele: "modèle",
  modeles: "modèles",
  periode: "période",
  plafond: "plafond",
  pourcent: "pourcentage",
  priorite: "priorité",
  privees: "privées",
  proprietaire: "propriétaire",
  reessais: "réessais",
  regle: "règle",
  regles: "règles",
  reglages: "réglages",
  repetitions: "répétitions",
  requete: "requête",
  requetes: "requêtes",
  reseau: "réseau",
  resultat: "résultat",
  resultats: "résultats",
  resume: "résumé",
  resumes: "résumés",
  retention: "rétention",
  reveil: "réveil",
  role: "rôle",
  roles: "rôles",
  schema: "schéma",
  securite: "sécurité",
  seuil: "seuil",
  simultanes: "simultanés",
  sous: "sous",
  supplementaires: "supplémentaires",
  telemetrie: "télémétrie",
  theme: "thème",
  themes: "thèmes",
  verification: "vérification",
  voisins: "voisins",
};

/** Suffixes d'unité : retirés du libellé et rendus en clair entre parenthèses. */
const UNITES: [RegExp, string][] = [
  [/_ms$/, "millisecondes"],
  [/_s$/, "secondes"],
  [/_(min|minutes)$/, "minutes"],
  [/_h$/, "heures"],
  [/_jours$/, "jours"],
  [/_mo$/, "Mo"],
  [/_ko$/, "Ko"],
  [/_(pourcent|pourcentage)$/, "%"],
];

export function uniteDe(cle: string): string | undefined {
  return UNITES.find(([motif]) => motif.test(cle))?.[1];
}

/** « delai_requete_s » -> « Délai requête (secondes) ». */
export function libelleDe(cle: string): string {
  let base = cle;
  const unite = uniteDe(cle);
  if (unite) base = base.replace(UNITES.find(([m]) => m.test(cle))![0], "");
  const mots = base.split("_").filter(Boolean).map((m) => MOTS[m] ?? m);
  const texte = mots.join(" ");
  const phrase = texte.charAt(0).toUpperCase() + texte.slice(1);
  return unite ? `${phrase} (${unite})` : phrase;
}

/**
 * Aide lisible : sans renvois aux exigences (EF-PLA-02, ADR 0026), sans balisage de code
 * doublé (``titre``), sans phrase vide.
 */
export function nettoyerAide(texte: string | undefined): string {
  if (!texte) return "";
  return texte
    .replace(/\s*\((?:(?:EF|ET|ENF)-[A-Z]+-\d+[a-z]?|ADR \d+|étape [\d.]+)(?:[ ,;]+(?:(?:EF|ET|ENF)-[A-Z]+-\d+[a-z]?|ADR \d+|étape [\d.]+|et))*\)/g, "")
    .replace(/``([^`]+)``/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

export function texteValeur(v: unknown): string {
  if (v === undefined || v === null) return "aucun";
  if (typeof v === "boolean") return v ? "oui" : "non";
  if (typeof v === "number") return String(v).replace(".", ",");
  if (typeof v === "string") return v === "" ? "vide" : v;
  if (Array.isArray(v)) return v.length ? v.map(texteValeur).join(", ") : "aucun";
  return JSON.stringify(v);
}
