// Plan du site (RGAA 12.1, 12.3, 12.4) et déclaration d'accessibilité (EF-ACC-10, ADR 0051).
// Les chiffres de l'audit viennent de docs/accessibilite/grille-rgaa-4.1.2.yaml ;
// tests/conformite/test_rgaa.py vérifie qu'ils restent identiques ici et dans la déclaration.

export type EntreePlan = { chemin: string; titre: string; sous?: EntreePlan[] };

export function PagePlan({ pages }: { pages: EntreePlan[] }) {
  return (
    <>
      <p>Toutes les pages de l'interface, dans l'ordre de la navigation principale.</p>
      <ul className="plan-site">
        {pages.map((p) => (
          <li key={p.chemin}>
            <a href={`#${p.chemin}`}>{p.titre}</a>
            {p.sous?.length ? (
              <ul>
                {p.sous.map((s) => (
                  <li key={s.chemin}>
                    <a href={`#${s.chemin}`}>{s.titre}</a>
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ul>
    </>
  );
}

export const AUDIT = {
  date: "10 décembre 2026",
  referentiel: "RGAA 4.1.2",
  conformes: 62,
  nonConformes: 0,
  nonApplicables: 33,
  aVerifier: 11,
};

export const ETAT_CONFORMITE = "audit interne en cours : partiellement vérifié";

export function PageAccessibilite() {
  const verifies = AUDIT.conformes + AUDIT.nonConformes;
  const taux = verifies ? Math.round((AUDIT.conformes / verifies) * 100) : 0;
  return (
    <>
      <p>
        Le projet Estran s'engage à rendre son interface accessible, conformément à l'article 47 de la loi n° 2005-102
        du 11 février 2005. Cette déclaration s'applique à l'interface web locale d'Estran (pages de cette application,
        portail de connexion et assistant de premier lancement).
      </p>
      <h2>État de conformité</h2>
      <p>
        État : <strong>{ETAT_CONFORMITE}</strong>. L'audit interne du {AUDIT.date} ({AUDIT.referentiel}) n'est pas
        terminé : {AUDIT.aVerifier} critères demandent encore un contrôle manuel avec des technologies d'assistance.
        Tant qu'il manque, aucune mention « partiellement » ou « totalement conforme » n'est revendiquée.
      </p>
      <h2>Résultats provisoires</h2>
      <ul>
        <li>
          {AUDIT.conformes} critères conformes et {AUDIT.nonConformes} non conformes sur les {verifies} critères
          applicables déjà vérifiés, soit {taux} % ;
        </li>
        <li>{AUDIT.nonApplicables} critères non applicables (pas de cadre, de média, de tableau de mise en forme…) ;</li>
        <li>{AUDIT.aVerifier} critères à vérifier avec NVDA, JAWS, VoiceOver ou Orca.</li>
      </ul>
      <h2>Établissement de cette déclaration</h2>
      <p>
        Technologies utilisées : HTML, CSS, JavaScript, WAI-ARIA. Tests automatiques à chaque modification de
        l'interface : axe-core sur chaque page et chaque thème livré, parcours au clavier, affichage à 320 px,
        espacement du texte redéfini, animations réduites. La grille complète et la déclaration sont dans le dossier
        <code> docs/accessibilite</code> du dépôt.
      </p>
      <h2>Retour d'information et contact</h2>
      <p>
        Si vous n'arrivez pas à accéder à un contenu ou à un service, signalez-le en ouvrant un ticket sur le dépôt du
        projet : une alternative accessible vous sera proposée.
      </p>
      <h2>Voies de recours</h2>
      <p>
        Si vous avez signalé un défaut d'accessibilité sans obtenir de réponse satisfaisante, vous pouvez écrire au
        Défenseur des droits ou contacter son délégué dans votre région.
      </p>
    </>
  );
}
