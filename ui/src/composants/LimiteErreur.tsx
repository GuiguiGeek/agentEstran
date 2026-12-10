// Limite d'erreur (ADR 0053) : une page qui plante n'emporte plus toute l'interface. Le
// message expliqué remplace la page fautive ; la navigation reste utilisable, et l'erreur
// part dans le journal du cœur (Journal, événement « interface.erreur ») pour le diagnostic.

import { Component } from "react";
import type { ErrorInfo, ReactNode } from "react";
import { signalerErreurInterface } from "../api";
import type { Explication } from "../api";
import { MessageErreur } from "./Erreur";

/** Morceau de l'interface chargé à la demande qui n'arrive pas (Coûts, Machine, Observation…). */
export function estErreurChargement(erreur: Error): boolean {
  const texte = `${erreur.name} ${erreur.message}`.toLowerCase();
  return (
    texte.includes("dynamically imported module") ||
    texte.includes("importing a module script failed") ||
    texte.includes("failed to fetch") ||
    texte.includes("chunkloaderror") ||
    texte.includes("mime type")
  );
}

export function explicationPlantage(erreur: Error): Explication {
  if (estErreurChargement(erreur)) {
    return {
      causes: [
        {
          cause: "Le cœur a été mis à jour ou relancé pendant que la fenêtre était ouverte : les fichiers de cette page ont changé.",
          resolution: "Rechargez la page avec le bouton ci-dessous.",
        },
        {
          cause: "Le cœur d'Estran ne répond plus.",
          resolution: "Attendez quelques secondes ; sinon « Relancer le cœur » depuis l'icône d'Estran près de l'horloge.",
        },
        {
          cause: "Un antivirus ou un filtre web bloque les fichiers JavaScript servis par le cœur.",
          resolution: "Autorisez l'adresse http://localhost (et 127.0.0.1) dans l'antivirus, puis rechargez.",
        },
      ],
      detail: `${erreur.name}: ${erreur.message}`,
    };
  }
  return {
    causes: [
      {
        cause: "Un défaut d'affichage de cette page, avec les données reçues.",
        resolution:
          "Rechargez la page. Si l'erreur revient, le détail ci-dessous et l'événement « interface.erreur » du Journal permettent de la corriger : transmettez-les.",
      },
      {
        cause: "Une donnée inattendue renvoyée par le cœur (version différente de l'interface).",
        resolution: "Rechargez la page (Ctrl+F5) pour reprendre l'interface servie par le cœur.",
      },
    ],
    detail: `${erreur.name}: ${erreur.message}`,
  };
}

type Props = { children: ReactNode; titre?: string };
type Etat = { erreur: Error | null };

export class LimiteErreur extends Component<Props, Etat> {
  state: Etat = { erreur: null };

  static getDerivedStateFromError(erreur: Error): Etat {
    return { erreur };
  }

  componentDidCatch(erreur: Error, info: ErrorInfo) {
    signalerErreurInterface({
      message: `${erreur.name}: ${erreur.message}`,
      page: window.location.hash || "#/",
      pile: `${erreur.stack ?? ""}\n${info.componentStack ?? ""}`.slice(0, 4000),
    });
  }

  render() {
    const { erreur } = this.state;
    if (!erreur) return this.props.children;
    return (
      <div className="page-en-erreur">
        <MessageErreur
          message={`${this.props.titre ? `La page « ${this.props.titre} »` : "Cette page"} n'a pas pu s'afficher.`}
          explication={explicationPlantage(erreur)}
        />
        <div className="actions">
          <button type="button" className="bouton" onClick={() => window.location.reload()}>
            Recharger la page
          </button>{" "}
          <a className="bouton secondaire" href="#/tableau-de-bord" onClick={() => this.setState({ erreur: null })}>
            Revenir au tableau de bord
          </a>
        </div>
      </div>
    );
  }
}
