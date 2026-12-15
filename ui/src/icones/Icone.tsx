// Icône du jeu marin (ADR 0081). Toujours décorative : le sens est porté par le texte visible
// ou par le nom accessible du contrôle qui la contient (aria-label), jamais par l'icône seule.
// Le trait suit la couleur du texte (currentColor) : thèmes, contraste élevé et couleurs
// forcées s'appliquent sans rien de plus. La taille suit celle du texte (em).

import { CHEMINS } from "./chemins";
import type { NomIcone } from "./chemins";

export type { NomIcone };

export function Icone({ nom, className }: { nom: NomIcone; className?: string }) {
  return (
    <svg
      className={className ? `icone ${className}` : "icone"}
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
    >
      <path d={CHEMINS[nom]} />
    </svg>
  );
}
