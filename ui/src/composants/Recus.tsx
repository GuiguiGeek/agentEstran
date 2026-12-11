// Morceaux du reçu d'une boucle (EF-TDB-06), repris par le détail d'une carte (ADR 0060) :
// libellés des statuts et historique des tours.

import type { MessageTour, RecuBoucle } from "../api";

export const STATUTS: Record<string, string> = {
  terminee: "Terminée",
  echouee: "Échouée",
  suspendue: "Suspendue",
  interrompue: "Interrompue",
  abandonnee: "Abandonnée",
  en_cours: "En cours",
};

const ROLES: Record<string, string> = {
  assistant: "Modèle",
  tool: "Résultat d'outil",
  user: "Consigne",
  system: "Système",
};

function texteAppel(a: MessageTour["appels_outils"][number]): string {
  const args = a.arguments === undefined ? "" : ` ${JSON.stringify(a.arguments)}`;
  return `${a.nom ?? "outil"}${args}`;
}

export function Tours({ tours }: { tours: NonNullable<RecuBoucle["tours"]> }) {
  if (!tours.length) return null;
  return (
    <details className="tours">
      <summary>Historique des tours ({tours.length})</summary>
      <ol className="liste-simple">
        {tours.map((t) => (
          <li key={t.rang}>
            <p className="petit">
              <strong>Tour {t.rang}</strong>
            </p>
            {t.messages.map((m, i) => (
              <div key={i} className="message-tour">
                <p className="petit attenue">{ROLES[m.role] ?? m.role}</p>
                {m.contenu ? <p className="texte-preserve">{m.contenu}</p> : null}
                {m.appels_outils.length ? (
                  <ul className="petit">
                    {m.appels_outils.map((a, j) => (
                      <li key={j}>
                        Appel : <code>{texteAppel(a)}</code>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ))}
          </li>
        ))}
      </ol>
    </details>
  );
}
