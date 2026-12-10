// Éléments communs aux étapes de l'assistant (ADR 0043) : résultat d'une vérification et
// boutons « Continuer » / « Passer cette étape ».

import { Button } from "react-aria-components";
import type { StatutEtape, Verification } from "../api";

export type PropsEtape = {
  /** Marque l'étape (faite ou passée) et passe à la suivante. */
  suite: (statut: Exclude<StatutEtape, "a_faire">) => Promise<void>;
};

/** Résultat immédiat d'une vérification, annoncé aux lecteurs d'écran (EF-INS-06). */
export function ResultatVerification({ resultat }: { resultat: Verification | null }) {
  return (
    <div role="status" className="resultat-verification">
      {resultat ? (
        <div className={`message ${resultat.ok ? "succes" : "erreur"}`}>
          <p>
            <span aria-hidden="true">{resultat.ok ? "✓ " : "✗ "}</span>
            {resultat.message}
          </p>
          {resultat.aide.length > 0 ? (
            <>
              <p className="petit">{resultat.ok ? "Ensuite :" : "Marche à suivre :"}</p>
              <ol className="marche-a-suivre">
                {resultat.aide.map((etape) => (
                  <li key={etape}>{etape}</li>
                ))}
              </ol>
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function ActionsEtape({
  libelle = "Continuer",
  enCours = false,
  desactive = false,
  passer,
  formulaire = true,
  onContinuer,
}: {
  libelle?: string;
  enCours?: boolean;
  desactive?: boolean;
  /** Absent : l'étape ne peut pas être passée. */
  passer?: () => void;
  /** Vrai : le bouton principal envoie le formulaire englobant. */
  formulaire?: boolean;
  onContinuer?: () => void;
}) {
  return (
    <div className="actions actions-assistant">
      <Button
        type={formulaire ? "submit" : "button"}
        className="bouton"
        isDisabled={enCours || desactive}
        onPress={formulaire ? undefined : onContinuer}
      >
        {enCours ? "Un instant…" : libelle}
      </Button>
      {passer ? (
        <Button className="bouton secondaire" onPress={passer} isDisabled={enCours}>
          Passer cette étape
        </Button>
      ) : null}
    </div>
  );
}

export function Erreur({ message }: { message: string | null }) {
  return message ? (
    <p className="message erreur" role="alert">
      {message}
    </p>
  ) : null;
}
