// Feuille du thème servie par l'API (jetons compilés en propriétés --estran-*, ET-THM-02).
// Les paramètres ?theme=, ?police= et ?schema= de l'adresse surchargent la configuration :
// aperçu d'un thème sans l'enregistrer, et tests axe-core de chaque thème (ET-ACC-02).

const SURCHARGES = ["theme", "police", "schema"] as const;

function adresseFeuille(): string {
  const page = new URLSearchParams(window.location.search);
  const params = new URLSearchParams();
  for (const cle of SURCHARGES) {
    const valeur = page.get(cle);
    if (valeur) params.set(cle, valeur);
  }
  params.set("v", String(Date.now()));
  return `/api/theme.css?${params}`;
}

export function rechargerTheme(): void {
  const lien = document.getElementById("feuille-theme");
  if (lien instanceof HTMLLinkElement) lien.href = adresseFeuille();
}
