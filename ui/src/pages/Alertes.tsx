// Alertes du superviseur (EF-ALR-03) : alertes ouvertes, acquittement, historique récent.
// Les règles, seuils, canaux et plages de silence sont dans config/alertes.yaml (EF-ALR-02).

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { api, CLASSES_GRAVITE, dateLisible, LIBELLES_GRAVITE } from "../api";
import type { Alerte, Alertes } from "../api";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

export const LIBELLES_REGLE: Record<string, string> = {
  budget: "Budget",
  erreurs: "Taux d'erreur",
  sans_progres: "Boucle sans progrès",
  module_muet: "Agent muet",
  disque: "Disque",
  fournisseur: "Fournisseur de modèles",
  approbation: "Approbation en attente",
  sauvegarde: "Sauvegarde",
};

function etatAlerte(a: Alerte): string {
  if (a.resolue_le) return `Résolue le ${dateLisible(a.resolue_le)}`;
  if (a.acquittee_le) return "Acquittée, toujours ouverte";
  return "Ouverte";
}

export function FicheAlerte({
  alerte,
  onAcquitter,
  titreNiveau = 3,
}: {
  alerte: Alerte;
  onAcquitter?: (a: Alerte) => void;
  titreNiveau?: 2 | 3;
}) {
  const Titre = titreNiveau === 2 ? "h2" : "h3";
  return (
    <article className={`fiche-alerte ${CLASSES_GRAVITE[alerte.gravite]}`}>
      <Titre className="fiche-alerte-titre">
        <span className={`pastille ${CLASSES_GRAVITE[alerte.gravite]}`}>
          {LIBELLES_GRAVITE[alerte.gravite]}
        </span>{" "}
        {alerte.titre}
      </Titre>
      {alerte.detail ? <p>{alerte.detail}</p> : null}
      <p className="petit attenue">
        {LIBELLES_REGLE[alerte.regle] ?? alerte.regle}
        {alerte.agent ? ` · agent ${alerte.agent}` : ""} · ouverte le {dateLisible(alerte.ouverte_le)}
        {alerte.occurrences > 1 ? ` · ${alerte.occurrences} constats` : ""} ·{" "}
        {alerte.notifiee_le ? `envoyée le ${dateLisible(alerte.notifiee_le)}` : "pas envoyée (silence ou interface seulement)"}
        {alerte.acquittee_le ? " · acquittée" : ""}
      </p>
      {onAcquitter && !alerte.acquittee_le ? (
        <Button className="bouton secondaire petit-bouton" onPress={() => onAcquitter(alerte)}>
          Acquitter<span className="visuellement-cache"> : {alerte.titre}</span>
        </Button>
      ) : null}
    </article>
  );
}

export function PageAlertes() {
  const { ecouter, annoncer } = useDirect();
  const [donnees, setDonnees] = useState<Alertes | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const connues = useRef<Set<string> | null>(null);

  const charger = useCallback(() => {
    api
      .alertes()
      .then((r) => {
        const precedentes = connues.current;
        if (precedentes) {
          const nouvelles = r.actives.filter((a) => !precedentes.has(a.id));
          const premiere = nouvelles[0];
          if (nouvelles.length === 1 && premiere) annoncer(`Nouvelle alerte : ${premiere.titre}.`);
          else if (nouvelles.length > 1) annoncer(`${nouvelles.length} nouvelles alertes.`);
        }
        connues.current = new Set(r.actives.map((a) => a.id));
        setDonnees(r);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [annoncer]);

  useEffect(charger, [charger]);
  useEffect(() => ecouter({ alertes: charger }), [ecouter, charger]);

  async function acquitter(alerte: Alerte) {
    try {
      await api.acquitter(alerte.id);
      annoncer(`Alerte « ${alerte.titre} » acquittée.`);
      charger();
    } catch (e) {
      setErreur((e as Error).message);
    }
  }

  if (donnees === null) {
    return erreur ? (
      <MessageErreur message={erreur} />
    ) : (
      <p>Chargement des alertes…</p>
    );
  }

  return (
    <>
      <p className="petit attenue">
        Règles, seuils, canaux et plages de silence : <code>config/alertes.yaml</code>. Les alertes
        partent sur Telegram, avec l'e-mail en secours.
      </p>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {!donnees.acquittement_disponible ? (
        <p className="message info">
          L'acquittement est possible quand l'interface est servie par le superviseur.
        </p>
      ) : null}
      <section aria-labelledby="titre-ouvertes">
        <h2 id="titre-ouvertes">Alertes ouvertes ({donnees.actives.length})</h2>
        {donnees.actives.length === 0 ? (
          <p>Aucune alerte ouverte.</p>
        ) : (
          <div className="liste-alertes">
            {donnees.actives.map((a) => (
              <FicheAlerte
                key={a.id}
                alerte={a}
                onAcquitter={donnees.acquittement_disponible ? acquitter : undefined}
              />
            ))}
          </div>
        )}
      </section>
      <section aria-labelledby="titre-historique">
        <h2 id="titre-historique">Historique récent</h2>
        {donnees.historique.length === 0 ? (
          <p>Aucune alerte jusqu'ici.</p>
        ) : (
          <div className="defilement" tabIndex={0} role="region" aria-labelledby="legende-historique">
            <table className="tableau">
              <caption id="legende-historique">
                {donnees.historique.length} dernières alertes, de la plus récente à la plus ancienne
              </caption>
              <thead>
                <tr>
                  <th scope="col">Ouverte le</th>
                  <th scope="col">Gravité</th>
                  <th scope="col">Règle</th>
                  <th scope="col">Alerte</th>
                  <th scope="col">État</th>
                </tr>
              </thead>
              <tbody>
                {donnees.historique.map((a) => (
                  <tr key={a.id}>
                    <td>{dateLisible(a.ouverte_le)}</td>
                    <td>
                      <span className={`pastille ${CLASSES_GRAVITE[a.gravite]}`}>
                        {LIBELLES_GRAVITE[a.gravite]}
                      </span>
                    </td>
                    <td>{LIBELLES_REGLE[a.regle] ?? a.regle}</td>
                    <td>{a.titre}</td>
                    <td>{etatAlerte(a)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
