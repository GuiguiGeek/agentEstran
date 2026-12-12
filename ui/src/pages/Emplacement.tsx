// Page « Emplacement des données » (ADR 0077) : chemin, ouverture du dossier, déplacement.

import { EmplacementDonnees } from "../composants/EmplacementDonnees";

export function PageEmplacement() {
  return (
    <>
      <p>
        Tout ce qu'Estran garde (configuration, bases, mémoire, sauvegardes, journaux) est dans un
        seul dossier. Vous pouvez le déplacer, par exemple vers un disque qui a plus de place.
      </p>
      <EmplacementDonnees />
    </>
  );
}
