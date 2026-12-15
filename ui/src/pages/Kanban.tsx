// Kanban d'un agent : colonnes par état, création de carte, déplacements au clavier.
// Pas de glisser-déposer : chaque carte a un menu « Déplacer vers » (RGAA 7.1, critère 2.5.7).
// « Travaux en cours » ne montre que les tâches actives (ADR 0078) : une tâche finie quitte
// le tableau, son résultat se lit dans sa conversation ; une case les réaffiche.

import { useCallback, useEffect, useState } from "react";
import {
  Button,
  Checkbox,
  Dialog,
  Heading,
  Menu,
  MenuItem,
  MenuTrigger,
  Modal,
  ModalOverlay,
  Popover,
} from "react-aria-components";
import { api, LIBELLES_ETATS_CARTE } from "../api";
import type { Carte, Kanban } from "../api";
import { Liste } from "../composants/Champs";
import { BoutonDetail } from "../composants/DetailCarte";
import { NouvelleCarte } from "../composants/NouvelleCarte";
import { useLargeur } from "../composants/Coquille";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

const TOUS = "__tous__";

export function PageKanban({ agentInitial }: { agentInitial?: string } = {}) {
  const { etat, ecouter, annoncer } = useDirect();
  const agents = etat?.agents.map((a) => a.nom) ?? [];
  const cleAgents = agents.join("\n");
  // « Tous les agents » par défaut (ADR 0083) ; « /kanban/<agent> » ouvre le filtre d'un agent.
  const [agent, setAgent] = useState<string>(agentInitial ?? TOUS);
  useEffect(() => {
    if (agentInitial) setAgent(agentInitial);
  }, [agentInitial]);
  const [projet, setProjet] = useState(TOUS);
  const [kanban, setKanban] = useState<Kanban | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [aConfirmer, setAConfirmer] = useState<Carte | null>(null);
  const [finies, setFinies] = useState(false);
  // Sur téléphone, les colonnes se replient (ADR 0082) : seules celles qui demandent de
  // l'attention sont ouvertes au départ.
  const telephone = useLargeur() === "telephone";
  const [ouvertes, setOuvertes] = useState<Set<string>>(() => new Set(OUVERTES_PAR_DEFAUT));

  const tous = agent === TOUS || !agents.includes(agent);
  const courant = tous ? null : agent;

  // Les kanbans de tous les agents sont lus ensemble : les compteurs du filtre restent justes
  // et « Tous les agents » montre une seule planche.
  const charger = useCallback(() => {
    const noms = cleAgents ? cleAgents.split("\n") : [];
    if (!noms.length) return;
    Promise.all(noms.map((nom) => api.kanban(nom)))
      .then((planches) => {
        setKanban(fusionner(planches));
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [cleAgents]);

  useEffect(charger, [charger]);
  useEffect(() => ecouter({ kanban: () => charger() }), [ecouter, charger]);

  async function deplacer(carte: Carte, vers: string) {
    try {
      await api.transitionner(carte.agent ?? courant ?? agents[0] ?? "", carte.id, vers);
      annoncer(`« ${carte.titre} » déplacée vers ${LIBELLES_ETATS_CARTE[vers] ?? vers}.`);
      charger();
    } catch (e) {
      setErreur((e as Error).message);
    }
  }

  if (!etat) return <p>Chargement…</p>;
  if (!agents.length) return <p>Aucun agent : le kanban appartient à un agent.</p>;

  const visibles = (c: Carte) => finies || !ETATS_FINIS.has(c.etat);
  const cartes = (kanban?.cartes ?? []).filter(
    (c) => (tous || c.agent === courant) && (projet === TOUS || c.projet === projet),
  );
  const compte = (nom: string | null) =>
    (kanban?.cartes ?? []).filter((c) => visibles(c) && (nom === null || c.agent === nom)).length;

  return (
    <>
      <div className="barre-outils">
        {agents.length > 1 ? (
          <div role="group" aria-label="Agents" className="filtre-agents">
            {[TOUS, ...agents].map((nom) => {
              const choisi = nom === TOUS ? tous : nom === courant;
              return (
                <Button
                  key={nom}
                  className={`bouton petit-bouton filtre-agent${choisi ? "" : " secondaire"}`}
                  aria-pressed={choisi}
                  onPress={() => {
                    setAgent(nom);
                    setProjet(TOUS);
                  }}
                >
                  {nom === TOUS ? "Tous les agents" : nom} ({compte(nom === TOUS ? null : nom)})
                </Button>
              );
            })}
          </div>
        ) : null}
        <Liste
          label="Projet"
          options={[
            { id: TOUS, libelle: "Tous les projets" },
            ...(kanban?.projets ?? []).map((p) => ({ id: p, libelle: p })),
          ]}
          valeur={projet}
          onChange={setProjet}
        />
        <Checkbox className="case" isSelected={finies} onChange={setFinies}>
          <span className="case-boite" aria-hidden="true" />
          <span>Afficher aussi les tâches terminées et annulées</span>
        </Checkbox>
        <NouvelleCarte
          agent={courant ?? agents[0]!}
          agents={agents}
          projets={kanban?.projets ?? []}
          apres={(carte) => {
            const ailleurs = carte.agent && carte.agent !== courant ? ` de ${carte.agent}` : "";
            if (carte.agent && courant && carte.agent !== courant) setAgent(TOUS);
            annoncer(`Carte « ${carte.titre} » créée dans « À faire »${ailleurs}.`);
            charger();
          }}
        />
      </div>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : null}
      {!kanban ? (
        <p>Chargement du kanban…</p>
      ) : (
        <div className="colonnes">
          {kanban.etats.filter((e) => finies || !ETATS_FINIS.has(e.id)).map((colonne) => {
            const contenu = cartes.filter((c) => c.etat === colonne.id);
            const id = `colonne-${colonne.id}`;
            const repliee = telephone && !ouvertes.has(colonne.id);
            return (
              <section key={colonne.id} className="colonne" aria-labelledby={id}>
                <h2 id={id}>
                  {telephone ? (
                    <Button
                      className="bouton bouton-colonne"
                      aria-expanded={!repliee}
                      aria-controls={`${id}-cartes`}
                      onPress={() =>
                        setOuvertes((o) => {
                          const suite = new Set(o);
                          if (suite.has(colonne.id)) suite.delete(colonne.id);
                          else suite.add(colonne.id);
                          return suite;
                        })
                      }
                    >
                      {colonne.libelle} <span className="compteur">({contenu.length})</span>
                    </Button>
                  ) : (
                    <>
                      {colonne.libelle} <span className="compteur">({contenu.length})</span>
                    </>
                  )}
                </h2>
                <div id={`${id}-cartes`} hidden={repliee}>
                  {contenu.length === 0 ? (
                    <p className="attenue petit">Aucune carte.</p>
                  ) : (
                    <ul className="cartes">
                      {contenu.map((carte) => (
                        <li key={carte.id}>
                          <FicheCarte
                            carte={carte}
                            tentativesMax={kanban.tentatives_max}
                            agent={carte.agent ?? courant ?? ""}
                          montrerAgent={tous}
                            deplacer={(vers) =>
                              vers === "annule" ? setAConfirmer(carte) : void deplacer(carte, vers)
                            }
                          />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </section>
            );
          })}
        </div>
      )}
      <ModalOverlay
        className="voile"
        isOpen={aConfirmer !== null}
        onOpenChange={(ouvert) => (!ouvert ? setAConfirmer(null) : undefined)}
        isDismissable
      >
        <Modal className="fenetre">
          <Dialog role="alertdialog">
            {({ close }) => (
              <>
                <Heading slot="title">Annuler la carte ?</Heading>
                <p>
                  « {aConfirmer?.titre} » passera dans « Annulé », un état final : elle ne
                  pourra plus être reprise.
                </p>
                <div className="actions">
                  <Button className="bouton secondaire" onPress={close} autoFocus>
                    Garder la carte
                  </Button>
                  <Button
                    className="bouton danger"
                    onPress={() => {
                      if (aConfirmer) void deplacer(aConfirmer, "annule");
                      close();
                    }}
                  >
                    Annuler la carte
                  </Button>
                </div>
              </>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </>
  );
}

/** Une planche pour plusieurs agents : chaque carte garde son agent. */
function fusionner(planches: Kanban[]): Kanban {
  const premiere = planches[0]!;
  return {
    agent: TOUS,
    etats: premiere.etats,
    projets: [...new Set(planches.flatMap((k) => k.projets))].sort(),
    cartes: planches.flatMap((k) => k.cartes.map((c) => ({ ...c, agent: c.agent ?? k.agent }))),
    tentatives_max: Math.max(...planches.map((k) => k.tentatives_max ?? 0)) || undefined,
  };
}

/** Colonnes ouvertes d'emblée sur téléphone : celles où une tâche avance ou attend. */
const OUVERTES_PAR_DEFAUT = ["en_cours", "en_attente_approbation", "bloque"];

/** Colonnes masquées par défaut : le résultat d'une tâche finie se lit dans sa conversation. */
const ETATS_FINIS = new Set(["termine", "annule"]);

/** Cartes suivies dans une conversation de l'accueil (ADR 0078). */
function aUneConversation(carte: Carte): boolean {
  const auteur = carte.auteur ?? "proprietaire";
  return !carte.parent && (auteur === "proprietaire" || auteur.startsWith("declencheur:"));
}

/** Cartes passées par au moins une boucle : leur détail montre résultat, tentatives, fichiers… */
const ETATS_AVEC_DETAIL = new Set([
  "en_cours",
  "en_attente_approbation",
  "en_validation",
  "termine",
  "bloque",
  "annule",
]);

function FicheCarte({
  carte,
  agent,
  montrerAgent,
  tentativesMax,
  deplacer,
}: {
  carte: Carte;
  agent: string;
  montrerAgent?: boolean;
  tentativesMax?: number;
  deplacer: (vers: string) => void;
}) {
  const titre = `carte-${carte.id}`;
  const tentative = (carte.nb_escalades ?? 0) + 1;
  return (
    <article className="fiche-carte" aria-labelledby={titre}>
      <h3 id={titre}>{carte.titre}</h3>
      <p className="petit attenue">
        {montrerAgent ? `${agent} · ` : ""}
        {carte.projet} · priorité {carte.priorite}
        {carte.priorite === 1 ? " (la plus haute)" : ""}
        {carte.niveau ? ` · niveau ${carte.niveau}` : ""}
        {carte.verrou_agent ? ` · tenue par ${carte.verrou_agent}` : ""}
        {carte.nb_escalades > 0
          ? ` · tentative ${tentative}${tentativesMax ? ` sur ${tentativesMax}` : ""}`
          : ""}
      </p>
      {carte.description ? <p className="description">{carte.description}</p> : null}
      {carte.livrable ? (
        <div className="livrable">
          <p className="petit">
            <strong>Résultat</strong>
          </p>
          <p className="texte-preserve">{carte.livrable}</p>
        </div>
      ) : null}
      {carte.motif ? <p className="petit">Motif : {carte.motif}</p> : null}
      {aUneConversation(carte) ? (
        <p className="petit">
          <a href={`#/conversation/de-carte/${encodeURIComponent(agent)}/${encodeURIComponent(carte.id)}`}>
            Ouvrir la conversation<span className="visuellement-cache"> de « {carte.titre} »</span>
          </a>
        </p>
      ) : null}
      {ETATS_AVEC_DETAIL.has(carte.etat) || carte.nb_escalades > 0 ? (
        <BoutonDetail agent={agent} carte={carte.id} titre={carte.titre} />
      ) : null}
      {carte.transitions.length > 0 ? (
        <MenuTrigger>
          <Button className="bouton secondaire petit-bouton">
            Déplacer vers…<span className="visuellement-cache"> (carte « {carte.titre} »)</span>
          </Button>
          <Popover className="surcouche">
            <Menu
              className="liste-options"
              onAction={(cle) => deplacer(String(cle))}
              aria-label={`Destinations de « ${carte.titre} »`}
            >
              {carte.transitions.map((t) => (
                <MenuItem key={t} id={t} className="option">
                  {LIBELLES_ETATS_CARTE[t] ?? t}
                </MenuItem>
              ))}
            </Menu>
          </Popover>
        </MenuTrigger>
      ) : null}
    </article>
  );
}
