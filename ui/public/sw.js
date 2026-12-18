// Service worker de l'application installable (ADR 0097).
// Il rend l'interface installable sur le téléphone et montre une page claire quand la machine
// d'Estran est injoignable. Il ne garde JAMAIS de réponse de l'API ni de page de l'interface :
// seules la page hors ligne et son icône sont en cache. Tout le reste passe par le réseau.
const CACHE = "estran-hors-ligne-v1";
const PAGE_HORS_LIGNE = "/hors-ligne.html";

self.addEventListener("install", (evenement) => {
  evenement.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll([PAGE_HORS_LIGNE, "/icones/icone.svg"]))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (evenement) => {
  evenement.waitUntil(
    caches
      .keys()
      .then((noms) => Promise.all(noms.filter((nom) => nom !== CACHE).map((nom) => caches.delete(nom))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (evenement) => {
  // Seules les navigations (ouverture d'une page) ont un repli ; le reste va au réseau tel quel.
  if (evenement.request.mode !== "navigate") return;
  evenement.respondWith(fetch(evenement.request).catch(() => caches.match(PAGE_HORS_LIGNE)));
});
