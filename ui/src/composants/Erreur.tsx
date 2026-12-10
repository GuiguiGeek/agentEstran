// Messages d'erreur expliqués (ADR 0053) : le message, puis les causes possibles avec, pour
// chacune, la résolution, et le détail technique repliable. Les explications viennent de
// l'API (champ « causes ») ou, à défaut, du catalogue par code HTTP de api.ts.

import type { ReactNode } from "react";
import { explicationDe } from "../api";
import type { Explication } from "../api";

export function MessageErreur({
  message,
  explication,
  prefixe,
}: {
  message: string | null | undefined;
  /** Sinon retrouvée d'après le message (erreur levée par api.ts). */
  explication?: Explication | null;
  prefixe?: ReactNode;
}) {
  if (!message) return null;
  const info = explication ?? explicationDe(message);
  return (
    <div className="message erreur message-explique" role="alert">
      <p>
        {prefixe}
        {message}
      </p>
      {info && info.causes.length > 0 ? (
        <>
          <p className="petit">{info.causes.length > 1 ? "Causes possibles et que faire :" : "Cause probable et que faire :"}</p>
          <ol className="causes">
            {info.causes.map((c) => (
              <li key={c.cause}>
                <strong>{c.cause}</strong>
                <br />
                {c.resolution}
              </li>
            ))}
          </ol>
        </>
      ) : null}
      {info?.detail ? (
        <details className="petit">
          <summary>Détail technique</summary>
          <code className="detail-technique">{info.detail}</code>
        </details>
      ) : null}
    </div>
  );
}
