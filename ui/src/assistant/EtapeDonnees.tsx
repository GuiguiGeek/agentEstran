// Étape « Emplacement des données » de l'assistant (ADR 0078) : garder le dossier proposé ou
// en choisir un autre avant que les données grossissent. Un déplacement redémarre Estran ;
// l'assistant reprend ensuite à l'étape suivante.

import { useState } from "react";
import { EmplacementDonnees } from "../composants/EmplacementDonnees";
import { ActionsEtape, Erreur } from "./communs";
import type { PropsEtape } from "./communs";
import { assistant } from "../api";

export function EtapeDonnees({ suite }: PropsEtape) {
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [demande, setDemande] = useState(false);
  return (
    <div>
      <EmplacementDonnees
        assistant
        apresChoix={async () => {
          await assistant.marquer("donnees", "faite");
        }}
        onDemande={() => setDemande(true)}
      />
      <Erreur message={erreur} />
      {demande ? null : (
        <ActionsEtape
          formulaire={false}
          libelle="Garder l'emplacement actuel"
          enCours={envoi}
          onContinuer={() => {
            setEnvoi(true);
            suite("faite")
              .catch((e: Error) => setErreur(e.message))
              .finally(() => setEnvoi(false));
          }}
        />
      )}
    </div>
  );
}
