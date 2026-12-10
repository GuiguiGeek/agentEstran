// Confirmation des actions destructrices (EF-GUI-05) : une fenêtre « alertdialog » qui nomme
// ce qui sera supprimé, le focus d'abord sur le bouton qui garde, l'erreur éventuelle affichée
// dans la fenêtre.

import { useState } from "react";
import { Button, Dialog, DialogTrigger, Heading, Modal, ModalOverlay } from "react-aria-components";

export function BoutonSuppression(props: {
  /** Texte du bouton, par exemple « Supprimer ». */
  libelle: string;
  /** Ce qui sera supprimé, nommé : « l'agent « veille » », « la source « notes » »… */
  cible: string;
  /** Conséquence en une phrase, affichée sous la question. */
  consequence: string;
  /** Texte du bouton de confirmation ; par défaut, le libellé. */
  confirmer?: string;
  onConfirmer: () => Promise<void>;
  petit?: boolean;
  desactive?: boolean;
}) {
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState(false);

  return (
    <DialogTrigger onOpenChange={(ouvert) => (ouvert ? setErreur(null) : undefined)}>
      <Button className={`bouton danger${props.petit ? " petit-bouton" : ""}`} isDisabled={props.desactive}>
        {props.libelle}
        <span className="visuellement-cache"> {props.cible}</span>
      </Button>
      <ModalOverlay className="voile" isDismissable={!enCours}>
        <Modal className="fenetre">
          <Dialog role="alertdialog">
            {({ close }) => (
              <>
                <Heading slot="title">
                  {props.confirmer ?? props.libelle} {props.cible} ?
                </Heading>
                <p>{props.consequence}</p>
                {erreur ? (
                  <p className="message erreur" role="alert">
                    {erreur}
                  </p>
                ) : null}
                <div className="actions">
                  <Button className="bouton secondaire" onPress={close} autoFocus>
                    Garder
                  </Button>
                  <Button
                    className="bouton danger"
                    isDisabled={enCours}
                    onPress={() => {
                      setEnCours(true);
                      props
                        .onConfirmer()
                        .then(close)
                        .catch((e: Error) => setErreur(e.message))
                        .finally(() => setEnCours(false));
                    }}
                  >
                    {props.confirmer ?? props.libelle} {props.cible}
                  </Button>
                </div>
              </>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </DialogTrigger>
  );
}
