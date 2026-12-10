// Éléments communs aux étapes de l'assistant (ADR 0043) : résultat d'une vérification et
// boutons « Continuer » / « Passer cette étape ».

import { Button } from "react-aria-components";
import type { StatutEtape, Verification } from "../api";
import { MessageErreur } from "../composants/Erreur";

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
          {resultat.causes && resultat.causes.length > 0 ? (
            <>
              <p className="petit">
                {resultat.causes.length > 1 ? "Causes possibles et que faire :" : "Cause probable et que faire :"}
              </p>
              <ol className="marche-a-suivre causes">
                {resultat.causes.map((c) => (
                  <li key={c.cause}>
                    <strong>{c.cause}</strong>
                    <br />
                    {c.resolution}
                  </li>
                ))}
              </ol>
            </>
          ) : null}
          {resultat.detail_technique ? (
            <details className="petit">
              <summary>Détail technique</summary>
              <code className="detail-technique">{resultat.detail_technique}</code>
            </details>
          ) : null}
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
    <MessageErreur message={message} />
  ) : null;
}
