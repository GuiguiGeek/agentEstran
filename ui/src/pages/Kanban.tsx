// Kanban d'un agent : colonnes par état, création de carte, déplacements au clavier.
// Pas de glisser-déposer : chaque carte a un menu « Déplacer vers » (RGAA 7.1, critère 2.5.7).

import { useCallback, useEffect, useState } from "react";
import {
  Button,
  Dialog,
  DialogTrigger,
  Form,
  Group,
  Heading,
  Input,
  Label,
  Menu,
  MenuItem,
  MenuTrigger,
  Modal,
  ModalOverlay,
  NumberField,
  Popover,
} from "react-aria-components";
import { api, LIBELLES_ETATS_CARTE } from "../api";
import type { Carte, Kanban } from "../api";
import { ChampTexte, Liste } from "../composants/Champs";
import { BoutonDetail } from "../composants/DetailCarte";
import { useDirect } from "../direct";
import { MessageErreur } from "../composants/Erreur";

const TOUS = "__tous__";

export function PageKanban({ agentInitial }: { agentInitial?: string } = {}) {
  const { etat, ecouter, annoncer } = useDirect();
  const agents = etat?.agents.map((a) => a.nom) ?? [];
  const [agent, setAgent] = useState<string | null>(agentInitial ?? null);
  useEffect(() => {
    if (agentInitial) setAgent(agentInitial);
  }, [agentInitial]);
  const [projet, setProjet] = useState(TOUS);
  const [kanban, setKanban] = useState<Kanban | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [aConfirmer, setAConfirmer] = useState<Carte | null>(null);

  const courant = agent ?? agents[0] ?? null;

  const charger = useCallback(() => {
    if (!courant) return;
    api
      .kanban(courant)
      .then((k) => {
        setKanban(k);
        setErreur(null);
      })
      .catch((e: Error) => setErreur(e.message));
  }, [courant]);

  useEffect(charger, [charger]);
  useEffect(
    () => ecouter({ kanban: (a) => (a === courant ? charger() : undefined) }),
    [ecouter, courant, charger],
  );

  async function deplacer(carte: Carte, vers: string) {
    try {
      await api.transitionner(carte.agent ?? courant ?? "", carte.id, vers);
      annoncer(`« ${carte.titre} » déplacée vers ${LIBELLES_ETATS_CARTE[vers] ?? vers}.`);
      charger();
    } catch (e) {
      setErreur((e as Error).message);
    }
  }

  if (!etat) return <p>Chargement…</p>;
  if (!courant) return <p>Aucun agent : le kanban appartient à un agent.</p>;

  const cartes = (kanban?.cartes ?? []).filter((c) => projet === TOUS || c.projet === projet);

  return (
    <>
      <div className="barre-outils">
        {agents.length > 1 ? (
          <Liste
            label="Agent"
            options={agents.map((a) => ({ id: a, libelle: a }))}
            valeur={courant}
            onChange={setAgent}
          />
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
        <NouvelleCarte
          agent={courant}
          projets={kanban?.projets ?? []}
          apres={(carte) => {
            annoncer(`Carte « ${carte.titre} » créée dans « À faire ».`);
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
          {kanban.etats.map((colonne) => {
            const contenu = cartes.filter((c) => c.etat === colonne.id);
            const id = `colonne-${colonne.id}`;
            return (
              <section key={colonne.id} className="colonne" aria-labelledby={id}>
                <h2 id={id}>
                  {colonne.libelle} <span className="compteur">({contenu.length})</span>
                </h2>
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
                          deplacer={(vers) =>
                            vers === "annule" ? setAConfirmer(carte) : void deplacer(carte, vers)
                          }
                        />
                      </li>
                    ))}
                  </ul>
                )}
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
  tentativesMax,
  deplacer,
}: {
  carte: Carte;
  agent: string;
  tentativesMax?: number;
  deplacer: (vers: string) => void;
}) {
  const titre = `carte-${carte.id}`;
  const tentative = (carte.nb_escalades ?? 0) + 1;
  return (
    <article className="fiche-carte" aria-labelledby={titre}>
      <h3 id={titre}>{carte.titre}</h3>
      <p className="petit attenue">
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

export function NouvelleCarte(props: {
  agent: string;
  projets: string[];
  apres: (carte: Carte) => void;
  /** Texte du bouton ; « Nouvelle carte » par défaut. */
  libelle?: string;
}) {
  const [projet, setProjet] = useState("");
  const [titre, setTitre] = useState("");
  const [description, setDescription] = useState("");
  const [criteres, setCriteres] = useState("");
  const [priorite, setPriorite] = useState(3);
  const [erreur, setErreur] = useState<string | null>(null);

  return (
    <DialogTrigger
      onOpenChange={(ouvert) => {
        if (ouvert) {
          setProjet(props.projets[0] ?? "");
          setTitre("");
          setDescription("");
          setCriteres("");
          setPriorite(3);
          setErreur(null);
        }
      }}
    >
      <Button className="bouton">{props.libelle ?? "Nouvelle carte"}</Button>
      <ModalOverlay className="voile" isDismissable>
        <Modal className="fenetre">
          <Dialog>
            {({ close }) => (
              <Form
                onSubmit={(e) => {
                  e.preventDefault();
                  api
                    .creerCarte(props.agent, {
                      projet,
                      titre,
                      description,
                      priorite,
                      criteres: criteres.split("\n"),
                    })
                    .then((carte) => {
                      close();
                      props.apres(carte);
                    })
                    .catch((err: Error) => setErreur(err.message));
                }}
              >
                <Heading slot="title">Nouvelle carte pour {props.agent}</Heading>
                <p className="petit attenue">Les champs marqués d'un astérisque sont obligatoires.</p>
                <ChampTexte label="Projet" valeur={projet} onChange={setProjet} requis autoFocus />
                <ChampTexte label="Titre" valeur={titre} onChange={setTitre} requis />
                <ChampTexte
                  label="Description"
                  valeur={description}
                  onChange={setDescription}
                  multiligne
                />
                <ChampTexte
                  label="Critères d'acceptation"
                  aide="Un critère par ligne."
                  valeur={criteres}
                  onChange={setCriteres}
                  multiligne
                />
                <NumberField
                  className="champ"
                  minValue={1}
                  maxValue={5}
                  value={priorite}
                  onChange={(v) => setPriorite(Number.isNaN(v) ? 3 : v)}
                >
                  <Label>Priorité (1 = la plus haute, 5 = la plus basse)</Label>
                  <Group className="groupe-nombre">
                    <Button slot="decrement" className="bouton secondaire" aria-label="Diminuer">
                      −
                    </Button>
                    <Input />
                    <Button slot="increment" className="bouton secondaire" aria-label="Augmenter">
                      +
                    </Button>
                  </Group>
                </NumberField>
                {erreur ? (
                  <MessageErreur message={erreur} />
                ) : null}
                <div className="actions">
                  <Button className="bouton secondaire" onPress={close}>
                    Fermer sans créer
                  </Button>
                  <Button type="submit" className="bouton">
                    Créer la carte
                  </Button>
                </div>
              </Form>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </DialogTrigger>
  );
}
