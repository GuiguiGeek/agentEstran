// Présentation des fichiers de configuration (ADR 0063) : ce qui passe en premier, ce qui va
// dans « Réglages avancés », les libellés en français courant, la largeur des champs et le
// contrôle dédié. Le schéma reste la source des types et de la validation ; ce fichier ne
// décide que de l'affichage. Les motifs sont des chemins où « * » remplace une entrée de
// dictionnaire ou de liste : « declencheurs.*.carte.titre ».

import { decrireCron, decrireDuree } from "./horaire";

export type Controle = "horaire" | "priorite" | "texte-long";
/** Listes tirées de l'installation, proposées dans un champ texte (saisie libre gardée). */
export type ListeInstallation = "agents" | "projets" | "modeles" | "niveaux";
export type Largeur = 2 | 3 | 4 | 5 | 6 | 7 | 8 | 12;

export type PresentationFichier = {
  /** Sections de premier niveau montrées en liste + fiche, avant tout le reste. */
  collections?: string[];
  /** Au premier niveau : seules ces clés (et les collections) restent hors de l'avancé. */
  premierNiveau?: string[];
  essentiels?: string[];
  avances?: string[];
  masques?: string[];
  libelles?: Record<string, string>;
  aides?: Record<string, string>;
  largeurs?: Record<string, Largeur>;
  controles?: Record<string, Controle>;
  listes?: Record<string, ListeInstallation>;
  /** Valeurs d'une liste fermée en clair. */
  options?: Record<string, Record<string, string>>;
  /** Ordre des clés d'un objet ; les autres suivent dans l'ordre du schéma. */
  ordre?: Record<string, string[]>;
  /** Champs visibles selon la valeur d'un autre champ du même objet. */
  selon?: Record<string, { champ: string; visibles: Record<string, string[]> }>;
  /** Ligne de résumé d'un élément de collection. */
  resumes?: Record<string, (objet: Record<string, unknown>, cle: string) => string>;
  /** Titre lisible d'une collection et de ses éléments. */
  noms?: Record<string, { liste: string; element: string; ajout?: string; champ?: string; exemple?: string }>;
};

const PRIORITES = { "1": "Urgente", "2": "Haute", "3": "Normale", "4": "Basse", "5": "Minime" };

const CARTE = {
  "*.carte": "Ce que l'agent doit faire",
  "*.carte.projet": "Projet",
  "*.carte.titre": "Titre de la carte",
  "*.carte.description": "Consignes",
  "*.carte.priorite": "Priorité",
  "*.carte.niveau": "Niveau de modèle",
  "*.carte.budget": "Budget par carte",
  "*.carte.echeance": "À rendre sous",
  "*.carte.criteres": "Critères de réussite",
  "*.carte.mode_validation": "Validation avant « Terminé »",
  "*.carte.sources": "Sources à consulter",
};

function jointure(morceaux: (string | false | undefined | null)[]): string {
  return morceaux.filter(Boolean).join(" · ");
}

const PLANIFICATION: PresentationFichier = {
  collections: ["declencheurs"],
  noms: { declencheurs: { liste: "Tâches planifiées", element: "tâche", ajout: "Nouvelle tâche planifiée", champ: "Nom de la nouvelle tâche", exemple: "revue-du-soir" } },
  masques: ["version_format"],
  libelles: {
    scrutation_s: "Examen des échéances (secondes)",
    reveil_s: "Réveil des agents (secondes)",
    webhooks: "Appels externes (webhooks)",
    "declencheurs.*.type": "Déclenchée par",
    "declencheurs.*.actif": "Active",
    "declencheurs.*.agent": "Agent",
    "declencheurs.*.description": "Note interne",
    "declencheurs.*.cron": "Horaire",
    "declencheurs.*.fuseau": "Fuseau horaire",
    "declencheurs.*.intervalle": "Toutes les",
    "declencheurs.*.secret": "Secret (signature ou jeton GitHub)",
    "declencheurs.*.depot": "Dépôt GitHub",
    "declencheurs.*.etiquette": "Étiquette des issues",
    "declencheurs.*.auteurs": "Auteurs autorisés",
    "declencheurs.*.commenter_resultat": "Publier le résultat dans l'issue",
    "declencheurs.*.chemins": "Dossiers surveillés",
    "declencheurs.*.motifs": "Fichiers concernés",
    "declencheurs.*.recursif": "Inclure les sous-dossiers",
    "declencheurs.*.canaux": "Canaux écoutés",
    "declencheurs.*.motif": "Message qui déclenche (expression régulière)",
    "declencheurs.*.chevauchement": "Si la précédente tourne encore",
    "declencheurs.*.rattrapage": "Rattraper une exécution manquée",
    "declencheurs.*.frequence_mois": "Exécutions par mois (estimation)",
    "declencheurs.*.cout_carte": "Coût estimé par carte",
    ...Object.fromEntries(Object.entries(CARTE).map(([k, v]) => [`declencheurs.${k}`, v])),
  },
  aides: {
    "declencheurs.*.carte": "La carte créée dans le kanban de l'agent à chaque déclenchement.",
    "declencheurs.*.agent": "L'agent qui reçoit la carte.",
    "declencheurs.*.description": "Pour vous : l'agent ne la lit pas.",
    "declencheurs.*.carte.titre": "Peut contenir {date}, {heure}, {declencheur}, {source} ou {donnees.cle}.",
    "declencheurs.*.carte.description": "Ce que l'agent doit faire, comme à un collègue. Mêmes champs que le titre.",
    "declencheurs.*.carte.echeance": "Durée comme « 4h », « 30m » ou « 2j ».",
    "declencheurs.*.carte.sources": "Adresses ou documents ajoutés aux consignes à chaque carte.",
    "declencheurs.*.intervalle": "Durée comme « 6h », « 30m » ou « 1j ».",
    "declencheurs.*.motifs": "Par exemple *.pdf.",
    "declencheurs.*.secret": "Nom du secret, jamais sa valeur.",
    "declencheurs.*.depot": "Sous la forme propriétaire/nom, par exemple moi/mon-depot.",
    "declencheurs.*.auteurs": "Identifiants GitHub dont les issues sont prises : leur texte devient la consigne.",
  },
  options: {
    "declencheurs.*.type": {
      cron: "À heure fixe",
      intervalle: "À intervalle",
      fichier: "Fichier reçu",
      message: "Message reçu",
      webhook: "Appel externe (webhook)",
      github: "Issue GitHub",
      manuel: "À la main",
    },
    "declencheurs.*.carte.priorite": PRIORITES,
    "declencheurs.*.chevauchement": { ignorer: "Ne pas relancer", autoriser: "Lancer quand même" },
    "declencheurs.*.carte.mode_validation": { auto_evaluation: "L'agent se relit", tests: "Par des tests", humain: "Par vous" },
  },
  ordre: {
    "declencheurs.*": ["actif", "agent", "carte", "type", "cron", "fuseau", "intervalle", "chemins", "motifs", "recursif", "canaux", "motif", "depot", "etiquette", "auteurs", "secret", "commenter_resultat"],
    "declencheurs.*.carte": ["projet", "echeance", "titre", "description", "criteres", "priorite", "sources"],
  },
  essentiels: ["declencheurs.*.actif", "declencheurs.*.carte", "declencheurs.*.carte.description", "declencheurs.*.carte.criteres", "declencheurs.*.carte.priorite", "declencheurs.*.carte.sources", "declencheurs.*.carte.echeance", "declencheurs.*.type", "declencheurs.*.cron", "declencheurs.*.fuseau"],
  avances: ["declencheurs.*.description", "declencheurs.*.chevauchement", "declencheurs.*.rattrapage", "declencheurs.*.frequence_mois", "declencheurs.*.cout_carte", "declencheurs.*.carte.niveau", "declencheurs.*.carte.budget", "declencheurs.*.carte.mode_validation"],
  selon: {
    "declencheurs.*": {
      champ: "type",
      visibles: {
        cron: ["cron", "fuseau"],
        intervalle: ["intervalle"],
        fichier: ["chemins", "motifs", "recursif"],
        message: ["canaux", "motif"],
        webhook: ["secret"],
        github: ["depot", "etiquette", "auteurs", "secret", "intervalle", "commenter_resultat"],
        manuel: [],
      },
    },
  },
  largeurs: {
    "declencheurs.*.actif": 2,
    "declencheurs.*.agent": 4,
    "declencheurs.*.carte.projet": 6,
    "declencheurs.*.carte.echeance": 6,
    "declencheurs.*.carte.titre": 12,
    "declencheurs.*.carte.criteres": 6,
    "declencheurs.*.carte.priorite": 6,
    "declencheurs.*.fuseau": 4,
  },
  listes: {
    "declencheurs.*.agent": "agents",
    "declencheurs.*.carte.projet": "projets",
    "declencheurs.*.carte.niveau": "niveaux",
  },
  controles: {
    "declencheurs.*.cron": "horaire",
    "declencheurs.*.carte.priorite": "priorite",
    "declencheurs.*.carte.description": "texte-long",
  },
  resumes: {
    declencheurs: (d) => {
      const type = String(d.type ?? "");
      const quand =
        type === "cron" && typeof d.cron === "string"
          ? decrireCron(d.cron)
          : type === "intervalle" && typeof d.intervalle === "string"
            ? `Toutes les ${decrireDuree(d.intervalle)}`
            : (PLANIFICATION.options?.["declencheurs.*.type"]?.[type] ?? type);
      return jointure([quand, d.actif === false ? "désactivée" : "active"]);
    },
  },
};

const MODELES: PresentationFichier = {
  collections: ["modeles"],
  noms: { modeles: { liste: "Modèles", element: "modèle", ajout: "Ajouter un modèle" } },
  libelles: {
    "modeles.*.nom": "Nom dans Estran",
    "modeles.*.fournisseur": "Fournisseur",
    "modeles.*.identifiant": "Modèle chez le fournisseur",
    "modeles.*.secret": "Clé d'accès (nom du secret)",
    "modeles.*.repli": "Si ce modèle échoue, passer à",
    "modeles.*.capacites": "Sait faire",
    "modeles.*.fenetre": "Contexte maximal (tokens)",
    "modeles.*.sortie_max": "Réponse maximale (tokens)",
    "modeles.*.prix": "Prix en $ par million de tokens",
    "modeles.*.prix.entree": "Entrée",
    "modeles.*.prix.sortie": "Sortie",
    "modeles.*.prix.cache_lu": "Cache lu",
    "modeles.*.prix.cache_ecrit": "Cache écrit",
    "modeles.*.point_acces": "Adresse du serveur",
    "modeles.*.tokenizer": "Comptage des tokens",
    "modeles.*.parametres": "Paramètres d'appel",
    "modeles.*.parametres.delai_s": "Délai maximal (secondes)",
    "modeles.*.parametres.effort": "Effort de réflexion",
    "modeles.*.parametres.budget_thinking": "Budget de réflexion (tokens)",
    "modeles.*.parametres.supplementaires": "Paramètres supplémentaires (JSON)",
    "modeles.*.limites": "Limites de débit",
    "modeles.*.profil": "Profil de consignes",
    "modeles.*.consignes": "Consignes propres au modèle",
  },
  aides: {
    "modeles.*.nom": "Celui que citent les rôles et le routage.",
    "modeles.*.secret": "Seul le nom est enregistré ici ; la valeur reste dans le coffre.",
    "modeles.*.point_acces": "Seulement pour un serveur compatible OpenAI (Ollama, llama.cpp, vLLM) ou un mandataire.",
    "modeles.*.profil": "Façon de guider le modèle : « Guidé » est appliqué par défaut pour un modèle local, « Standard » sinon.",
    "modeles.*.consignes": "Instructions ajoutées au prompt système uniquement pour ce modèle.",
  },
  options: {
    "modeles.*.capacites": {
      outils: "Utiliser des outils",
      thinking: "Réfléchir avant de répondre",
      vision: "Lire des images",
      sortie_structuree: "Réponse structurée (JSON)",
      cache_prompt: "Cache du prompt",
    },
    "modeles.*.tokenizer": { api: "Par l'API", estimation: "Estimation locale" },
    "modeles.*.fournisseur": { anthropic: "Anthropic", google: "Google", openai: "OpenAI", "compatible-openai": "Serveur compatible OpenAI (local)" },
    "modeles.*.profil": {
      guide: "Guidé (recommandé pour les modèles locaux)",
      standard: "Standard",
      autonome: "Autonome (sans consignes supplémentaires)",
    },
  },
  controles: { "modeles.*.consignes": "texte-long" },
  listes: { "modeles.*.repli": "modeles" },
  ordre: { "modeles.*": ["nom", "fournisseur", "identifiant", "secret", "point_acces", "repli", "capacites", "fenetre", "sortie_max", "prix"] },
  essentiels: ["modeles.*.secret", "modeles.*.repli", "modeles.*.capacites", "modeles.*.point_acces"],
  avances: ["modeles.*.tokenizer", "modeles.*.parametres", "modeles.*.limites", "modeles.*.profil", "modeles.*.consignes"],
  largeurs: {
    "modeles.*.nom": 4,
    "modeles.*.fournisseur": 4,
    "modeles.*.identifiant": 4,
    "modeles.*.secret": 6,
    "modeles.*.repli": 6,
    "modeles.*.point_acces": 12,
    "modeles.*.fenetre": 3,
    "modeles.*.sortie_max": 3,
    "modeles.*.prix": 6,
    "modeles.*.prix.entree": 3,
    "modeles.*.prix.sortie": 3,
    "modeles.*.prix.cache_lu": 3,
    "modeles.*.prix.cache_ecrit": 3,
  },
  resumes: {
    modeles: (m) => {
      const prix = m.prix as { entree?: number; sortie?: number } | undefined;
      const gratuit = !prix?.entree && !prix?.sortie;
      const fournisseur = String(m.fournisseur ?? "");
      const nom = MODELES.options?.["modeles.*.fournisseur"]?.[fournisseur] ?? fournisseur;
      const montant = (n: number | undefined) => (n ?? 0).toLocaleString("fr-FR");
      return jointure([nom.replace(" (local)", ""), gratuit ? "gratuit" : `${montant(prix?.entree)} / ${montant(prix?.sortie)} $`]);
    },
  },
};

const AGENTS: PresentationFichier = {
  collections: ["agents"],
  premierNiveau: [],
  masques: ["version_format"],
  noms: { agents: { liste: "Agents", element: "agent", ajout: "Nouvel agent", champ: "Identifiant du nouvel agent", exemple: "veilleur" }, salons: { liste: "Salons", element: "salon" } },
  libelles: {
    salons: "Salons du forum",
    limites: "Limites des échanges",
    sous_agents: "Sous-agents",
    resumes: "Résumés des salons",
    ressources: "Ressources partagées",
    "agents.*.titre": "Nom affiché",
    "agents.*.role": "Rôle",
    "agents.*.description": "Ce qu'il fait",
    "agents.*.competences": "Compétences",
    "agents.*.projets": "Projets suivis",
    "agents.*.modeles": "Modèles permis",
    "agents.*.outils": "Outils permis",
    "agents.*.canaux": "Canaux",
    "agents.*.abonnements": "Abonnements au forum",
    "agents.*.accepte_delegations": "Accepte les tâches d'autres agents",
    "agents.*.sous_agents": "Peut lancer des sous-agents",
    "agents.*.suspendu": "Suspendu",
    "agents.*.priorite": "Priorité d'accès aux ressources",
    "agents.*.quotas": "Quotas (secondes par heure)",
  },
  options: { "agents.*.priorite": PRIORITES },
  controles: { "agents.*.priorite": "priorite", "agents.*.description": "texte-long" },
  ordre: { "agents.*": ["titre", "role", "suspendu", "description", "projets", "competences"] },
  essentiels: ["agents.*.titre", "agents.*.role", "agents.*.description", "agents.*.projets", "agents.*.competences", "agents.*.suspendu"],
  avances: ["agents.*.abonnements", "agents.*.quotas", "agents.*.priorite", "agents.*.modeles", "agents.*.outils", "agents.*.canaux", "agents.*.accepte_delegations", "agents.*.sous_agents"],
  largeurs: { "agents.*.titre": 6, "agents.*.role": 4, "agents.*.suspendu": 2, "agents.*.projets": 6, "agents.*.competences": 6 },
  resumes: { agents: (a) => jointure([String(a.role ?? ""), a.suspendu ? "suspendu" : ""]) },
};

const PROACTIF: PresentationFichier = {
  collections: ["projets"],
  premierNiveau: ["actif", "budget_quotidien", "agents"],
  masques: ["version_format"],
  noms: { projets: { liste: "Thèmes par projet", element: "projet", ajout: "Ajouter un projet", champ: "Projet à explorer", exemple: "site-perso" } },
  libelles: {
    actif: "Recherche proactive active",
    budget_quotidien: "Budget quotidien par agent",
    intervalle_minutes: "Délai entre deux recherches (minutes)",
    tours_max: "Appels de modèle par recherche",
    propositions_max: "Tâches proposées par recherche, au plus",
    niveau: "Niveau de modèle",
    categories: "Outils permis",
    sans_approbation: "Sans attendre votre accord",
    liens_connus_seulement: "Seulement des liens déjà rencontrés",
    "projets.*.themes": "Thèmes à explorer",
    "projets.*.themes.*.sujet": "Sujet",
    "projets.*.themes.*.consignes": "Consignes",
    "projets.*.themes.*.sources": "Sources à consulter",
  },
  controles: { "projets.*.themes.*.consignes": "texte-long" },
  listes: { niveau: "niveaux" },
  resumes: { projets: (p) => `${Array.isArray(p.themes) ? p.themes.length : 0} thème(s)${p.actif === false ? " · coupé" : ""}` },
};

const BUDGETS: PresentationFichier = {
  masques: ["version_format"],
  libelles: {
    seuil_alerte: "Seuil d'alerte (part du plafond)",
    confirmation_au_dela: "Demander confirmation au-delà de",
    carte: "Plafond par carte",
    global: "Plafonds globaux",
    agents: "Plafonds par agent",
    projets: "Plafonds par projet",
  },
};

const ESTRAN: PresentationFichier = {
  premierNiveau: ["langue", "profil_materiel", "canaux", "sauvegardes"],
  essentiels: [
    "canaux.telegram",
    "canaux.telegram.*",
    "canaux.email",
    "canaux.email.actif",
    "canaux.email.adresse",
    "canaux.email.utilisateur",
    "canaux.email.secret_mot_de_passe",
    "canaux.email.smtp_hote",
    "canaux.email.imap_hote",
    "canaux.email.adresses_autorisees",
  ],
  libelles: {
    dossier_donnees: "Dossier des données",
    profil_materiel: "Type de machine",
    api: "Interface web et API locale",
    depot_etat: "Dépôt d'état (sauvegarde versionnée)",
    boucle: "Boucle des agents",
    compaction: "Compaction du contexte",
    superviseur: "Superviseur",
  },
};

const PRESENTATIONS: Record<string, PresentationFichier> = {
  planification: PLANIFICATION,
  modeles: MODELES,
  agents: AGENTS,
  proactif: PROACTIF,
  budgets: BUDGETS,
  estran: ESTRAN,
};

const VIDE: PresentationFichier = {};

export function presentationDe(nom: string): PresentationFichier {
  const p = PRESENTATIONS[nom] ?? VIDE;
  // version_format n'est jamais à modifier à la main.
  return { ...p, masques: [...(p.masques ?? []), "version_format"] };
}

export function motifDe(chemin: (string | number)[], etoiles: Set<number>): string {
  return chemin.map((p, i) => (etoiles.has(i) || typeof p === "number" ? "*" : String(p))).join(".");
}

/** Le motif correspond-il ? « * » vaut un segment ; un motif court commençant par « * » s'ancre à la fin. */
export function correspond(motif: string, cible: string): boolean {
  if (motif === cible) return true;
  const m = motif.split(".");
  const c = cible.split(".");
  if (m.length > c.length) return false;
  const debut = m[0] === "*" ? c.length - m.length : 0;
  if (m[0] !== "*" && m.length !== c.length) return false;
  return m.every((x, i) => x === "*" || x === c[debut + i]);
}

export function chercher<T>(table: Record<string, T> | undefined, motif: string): T | undefined {
  if (!table) return undefined;
  if (motif in table) return table[motif];
  for (const [cle, valeur] of Object.entries(table)) if (correspond(cle, motif)) return valeur;
  return undefined;
}

export function dans(liste: string[] | undefined, motif: string): boolean {
  return liste?.some((x) => correspond(x, motif)) ?? false;
}
