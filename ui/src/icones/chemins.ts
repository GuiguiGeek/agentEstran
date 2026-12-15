// Tracés du jeu d'icônes marines d'Estran (ADR 0081) : grille de 24 px, un seul chemin par
// icône, dessiné pour un trait de 1,75 px arrondi. Dessins originaux, sous la licence du dépôt.

export const CHEMINS = {
  /** Accueil : cabane sur pilotis. */
  cabane: "M3 11 12 4l9 7M6 9.5V16h12V9.5M10 16v-4h4v4M8 16v3M16 16v3M3 20.5c1.5 0 1.5-1 3-1s1.5 1 3 1 1.5-1 3-1 1.5 1 3 1 1.5-1 3-1 1.5 1 3 1",
  /** Nouvelle conversation : bouteille à la mer. */
  bouteille: "M10 3h4M10.5 3v3c-2 .9-3 2.4-3 4.5V19a2 2 0 0 0 2 2h5a2 2 0 0 0 2-2v-8.5c0-2.1-1-3.6-3-4.5V3M12 12v5M9.5 14.5h5",
  /** Travaux en cours : voilier en route. */
  voilier: "M12 3v13M12 4.5 18 14h-6M10.5 7 6 14h4.5M3.5 16h17l-2.5 3.5h-12zM3 21.5c1.5 0 1.5-.8 3-.8s1.5.8 3 .8 1.5-.8 3-.8 1.5.8 3 .8 1.5-.8 3-.8 1.5.8 3 .8",
  /** Tâches planifiées : horloge des marées. */
  maree: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18M12 7v4.5l3 1.5M6 16.5c1 0 1-.8 2-.8s1 .8 2 .8 1-.8 2-.8 1 .8 2 .8 1-.8 2-.8 1 .8 2 .8",
  /** Connaissances : nautile. */
  nautile: "M13 12A1 1 0 0 1 15 12A3 3 0 0 1 9 12A5 5 0 0 1 19 12A7 7 0 0 1 5 12",
  /** Bible des projets : carte marine. */
  carte: "M3 6.5 9 4.5l6 2 6-2v13l-6 2-6-2-6 2zM9 4.5v13M15 6.5v13",
  /** Agents : crabe de l'estran. */
  crabe: "M7 14a5 3.5 0 1 0 10 0 5 3.5 0 1 0-10 0M10 10.8V8.5M14 10.8V8.5M7.3 15.5 4 17M8 17.3l-2.5 2.2M16.7 15.5 20 17M16 17.3l2.5 2.2M8 12 5.5 9M5.5 9A1.7 1.7 0 1 1 7.8 8.2M16 12l2.5-3M18.5 9a1.7 1.7 0 1 0-2.3-.8",
  /** Paramètres : barre à roue. */
  gouvernail: "M12 6a6 6 0 1 1 0 12 6 6 0 0 1 0-12M12 10.5a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3M12 2.5v19M2.5 12h19M5.3 5.3l13.4 13.4M18.7 5.3 5.3 18.7",
  /** Alertes : phare. */
  phare: "M9 21l1.5-11h3L15 21zM10 10V7h4v3M9.5 7 12 4.5 14.5 7M3.5 5.5l3.5 1.5M3.5 11l3.5-1.5M20.5 5.5 17 7M20.5 11 17 9.5M5 21h14",
  /** Observation : longue-vue. */
  longuevue: "M3.5 13.5 15 8l1.8 3.6-11.5 5.6zM15.8 7.6l3.4-1.6 1.8 3.6-3.4 1.6M10 14.8 7.5 21M11 14.4l3 6.6",
  /** Débogage : nasse à bogues. */
  nasse: "M4 4h16M5 4l3 16h8l3-16M5.8 9h12.4M7 14.5h10M10 4l.7 16M14 4l-.7 16",
  /** Sauvegardes : ancre. */
  ancre: "M12 3a2 2 0 1 1 0 4 2 2 0 0 1 0-4M12 7v14M8.5 10h7M5 13.5a7 7 0 0 0 14 0M3.5 15 5 13.5 6.5 15M17.5 15l1.5-1.5 1.5 1.5",
  /** Emplacement des données : coffre. */
  coffre: "M4 10h16v9H4zM4 10V8.5A3.5 3.5 0 0 1 7.5 5h9A3.5 3.5 0 0 1 20 8.5V10M11 11.5h2v3h-2z",
  /** Tableau de bord : rose des vents. */
  rose: "M12 2.5l2.2 7.3 7.3 2.2-7.3 2.2-2.2 7.3-2.2-7.3L2.5 12l7.3-2.2zM12 10.5v3",
  /** Coûts : coquille Saint-Jacques. */
  coquille: "M12 20.5 4.5 11a7.5 7.5 0 0 1 15 0zM12 20.5 8.5 5.6M12 20.5V4.5M12 20.5l3.5-14.9M10 20.5h4",
  /** Machine : hélice. */
  helice: "M12 10a2 2 0 1 1 0 4 2 2 0 0 1 0-4M12 10C10.5 7 11 4 13 3c1.5 1.5 1.2 4.5-1 7M13.8 13c3.3-.2 6 1.3 6.2 3.6-2 .6-4.7-.8-6.2-3.6M10.2 13c-1.8 2.8-4.5 4.1-6.4 3.4.4-2.2 3.1-3.6 6.4-3.4",
  /** Journal : livre de bord. */
  carnet: "M6 3h12v18H6zM9 3v18M12 8h4M12 11.5h4M12 15h3",
  /** Conversations : bulle. */
  bulle: "M4 5h16v11H9l-5 4zM8 10c.9 0 .9-.8 1.8-.8s.9.8 1.8.8.9-.8 1.8-.8.9.8 1.8.8",
  /** Rechercher. */
  loupe: "M10.5 4a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13M15.5 15.5 20 20",
  /** Fichier produit. */
  fichier: "M7 3h7l4 4v14H7zM14 3v4h4M9.5 14c.9 0 .9-.8 1.8-.8s.9.8 1.8.8.9-.8 1.8-.8",
  /** Ouvrir avec l'application. */
  ouvrir: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  /** Afficher dans le dossier. */
  dossier: "M3 6h6l2 2h10v11H3z",
  /** Télécharger. */
  telecharger: "M12 4v11M7.5 10.5 12 15l4.5-4.5M4 20h16",
  /** Réduire le menu. */
  reduire: "M4 4h16v16H4zM9 4v16M16 9.5 13.5 12l2.5 2.5",
  /** Déplier le menu. */
  deplier: "M4 4h16v16H4zM9 4v16M13.5 9.5 16 12l-2.5 2.5",
  /** Ouvrir le menu (téléphone). */
  menu: "M4 7h16M4 12h16M4 17h16",
  /** Attend votre accord : pavillon hissé. */
  pavillon: "M6 21V3.5M6 4h12l-2.5 4 2.5 4H6",
  /** Au travail : vagues. */
  vague: "M2.5 10c1.6 0 1.6-1.5 3.2-1.5S7.3 10 8.9 10s1.6-1.5 3.2-1.5 1.6 1.5 3.2 1.5 1.6-1.5 3.2-1.5 1.6 1.5 3 1.5M2.5 15.5c1.6 0 1.6-1.5 3.2-1.5s1.6 1.5 3.2 1.5 1.6-1.5 3.2-1.5 1.6 1.5 3.2 1.5 1.6-1.5 3.2-1.5 1.6 1.5 3 1.5",
  /** Bloqué : rocher. */
  rocher: "M3 19.5 6.5 12l3 2 3.5-7 4 6 4 6.5zM3 21.5h18",
  /** Au repos : lune (marée basse). */
  lune: "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5",
  /** Fermer. */
  fermer: "M6 6l12 12M18 6 6 18",
  /** Ajouter. */
  plus: "M12 5v14M5 12h14",
  /** Autres actions. */
  points: "M5.5 12h.01M12 12h.01M18.5 12h.01",
  /** Se déconnecter : sortie. */
  sortie: "M10 4H5v16h5M14 8l4 4-4 4M18 12H9",
  /** Terminé : arrivée au port. */
  port: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18M8 12.2l2.8 2.8L16 9.5",
} as const;

export type NomIcone = keyof typeof CHEMINS;
