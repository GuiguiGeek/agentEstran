// Fenêtre « Nouvelle carte » (ADR 0063) : ce qui change à chaque fois d'abord (titre,
// consignes, agent, projet, échéance, critères, priorité), le reste dans « Réglages avancés »
// replié avec ses valeurs par défaut écrites en clair.

import { useEffect, useState } from "react";
import {
  Button,
  ComboBox,
  Dialog,
  DialogTrigger,
  FieldError,
  Form,
  Heading,
  Input,
  Label,
  ListBox,
  ListBoxItem,
  Modal,
  ModalOverlay,
  Popover,
  Radio,
  RadioGroup,
} from "react-aria-components";
import { api } from "../api";
import type { Carte } from "../api";
import { ChampTexte, Etiquettes, Liste } from "./Champs";
import { MessageErreur } from "./Erreur";

/** Choix « rien » des listes (une clé vide n'est pas permise). */
const AUCUN = "__aucun__";

const PRIORITES = [
  { id: "1", libelle: "Urgente" },
  { id: "2", libelle: "Haute" },
  { id: "3", libelle: "Normale" },
  { id: "4", libelle: "Basse" },
  { id: "5", libelle: "Minime" },
];

const ECHEANCES = [
  { id: AUCUN, libelle: "Sans échéance" },
  { id: "1h", libelle: "Dans l'heure" },
  { id: "4h", libelle: "Sous 4 heures" },
  { id: "1j", libelle: "Sous 24 heures" },
  { id: "3j", libelle: "Sous 3 jours" },
  { id: "1sem", libelle: "Sous une semaine" },
];

const VALIDATIONS = [
  { id: AUCUN, libelle: "Aucune (défaut)" },
  { id: "auto_evaluation", libelle: "L'agent se relit" },
  { id: "tests", libelle: "Par des tests" },
  { id: "humain", libelle: "Par vous" },
];

/** Niveaux du routeur lus dans roles.yaml ; aucun si le fichier est illisible ici. */
function useNiveaux(actif: boolean): string[] {
  const [niveaux, setNiveaux] = useState<string[]>([]);
  useEffect(() => {
    if (!actif) return;
    api
      .lireConfiguration("roles")
      .then((d) => {
        const n = (d.valeur as { niveaux?: Record<string, unknown> }).niveaux;
        setNiveaux(n ? Object.keys(n) : []);
      })
      .catch(() => setNiveaux([]));
  }, [actif]);
  return niveaux;
}

export function NouvelleCarte(props: {
  agent: string;
  projets: string[];
  apres: (carte: Carte) => void;
  /** Agents proposés ; sans liste, la carte va à `agent`. */
  agents?: string[];
  /** Texte du bouton ; « Nouvelle carte » par défaut. */
  libelle?: string;
}) {
  const [ouvert, setOuvert] = useState(false);
  const [agent, setAgent] = useState(props.agent);
  const [projets, setProjets] = useState<string[]>(props.projets);
  const [projet, setProjet] = useState("");
  const [titre, setTitre] = useState("");
  const [description, setDescription] = useState("");
  const [criteres, setCriteres] = useState<string[]>([]);
  const [priorite, setPriorite] = useState("3");
  const [echeance, setEcheance] = useState(AUCUN);
  const [niveau, setNiveau] = useState(AUCUN);
  const [budget, setBudget] = useState("");
  const [validation, setValidation] = useState(AUCUN);
  const [sources, setSources] = useState<string[]>([]);
  const [erreur, setErreur] = useState<string | null>(null);
  const niveaux = useNiveaux(ouvert);

  // Projets de l'agent choisi : proposés, mais un nouveau nom reste possible.
  useEffect(() => {
    if (!ouvert) return;
    const recus = (liste: string[]) => {
      setProjets(liste);
      // Projet encore vide : le premier projet connu de l'agent est proposé.
      setProjet((p) => p || liste[0] || "");
    };
    if (agent === props.agent && props.projets.length) {
      recus(props.projets);
      return;
    }
    api
      .kanban(agent)
      .then((k) => recus(k.projets))
      .catch(() => setProjets([]));
  }, [ouvert, agent, props.agent, props.projets]);

  const avances = [niveau !== AUCUN, budget.trim() !== "", validation !== AUCUN].filter(Boolean).length + (sources.length ? 1 : 0);
  const budgetLu = budget.trim() ? Number(budget.trim().replace(",", ".")) : null;
  const budgetInvalide = budgetLu !== null && (Number.isNaN(budgetLu) || budgetLu < 0);

  return (
    <DialogTrigger
      isOpen={ouvert}
      onOpenChange={(o) => {
        setOuvert(o);
        if (o) {
          setAgent(props.agent);
          setProjet(props.projets[0] ?? "");
          setTitre("");
          setDescription("");
          setCriteres([]);
          setPriorite("3");
          setEcheance(AUCUN);
          setNiveau(AUCUN);
          setBudget("");
          setValidation(AUCUN);
          setSources([]);
          setErreur(null);
        }
      }}
    >
      <Button className="bouton">{props.libelle ?? "Nouvelle carte"}</Button>
      <ModalOverlay className="voile" isDismissable>
        <Modal className="fenetre fenetre-carte">
          <Dialog>
            {({ close }) => (
              <Form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (budgetInvalide) return;
                  api
                    .creerCarte(agent, {
                      projet,
                      titre,
                      description,
                      priorite: Number(priorite),
                      criteres,
                      echeance: echeance === AUCUN ? null : echeance,
                      niveau: niveau === AUCUN ? null : niveau,
                      budget: budgetLu,
                      mode_validation: validation === AUCUN ? null : validation,
                      sources,
                    })
                    .then((carte) => {
                      close();
                      props.apres(carte);
                    })
                    .catch((err: Error) => setErreur(err.message));
                }}
              >
                <Heading slot="title">Nouvelle carte pour {agent}</Heading>
                <p className="petit attenue">Décrivez la tâche ; le reste a déjà une valeur. Les champs marqués d'un astérisque sont obligatoires.</p>
                <div className="grille-12">
                  <div className="col-12">
                    <ChampTexte label="Titre" valeur={titre} onChange={setTitre} requis autoFocus />
                  </div>
                  <div className="col-12">
                    <ChampTexte
                      label="Consignes"
                      aide="Ce que l'agent doit faire, comme à un collègue."
                      valeur={description}
                      onChange={setDescription}
                      multiligne
                    />
                  </div>
                  {props.agents && props.agents.length > 1 ? (
                    <div className="col-4">
                      <Liste
                        label="Agent"
                        options={props.agents.map((a) => ({ id: a, libelle: a }))}
                        valeur={agent}
                        onChange={setAgent}
                      />
                    </div>
                  ) : null}
                  <div className={props.agents && props.agents.length > 1 ? "col-4" : "col-6"}>
                    <ComboBox
                      className="champ"
                      inputValue={projet}
                      onInputChange={setProjet}
                      allowsCustomValue
                      isRequired
                      validationBehavior="native"
                    >
                      <Label>
                        Projet<span aria-hidden="true"> *</span>
                      </Label>
                      <div className="groupe-combo">
                        <Input />
                        <Button className="bouton secondaire combo-bouton" aria-label="Liste des valeurs connues">
                          <span aria-hidden="true">▾</span>
                        </Button>
                      </div>
                      <FieldError className="champ-erreur" />
                      <Popover className="surcouche">
                        <ListBox className="liste-options" items={projets.map((p) => ({ id: p }))}>
                          {(p) => (
                            <ListBoxItem className="option" id={p.id} textValue={p.id}>
                              {p.id}
                            </ListBoxItem>
                          )}
                        </ListBox>
                      </Popover>
                    </ComboBox>
                  </div>
                  <div className={props.agents && props.agents.length > 1 ? "col-4" : "col-6"}>
                    <Liste label="À rendre" options={ECHEANCES} valeur={echeance} onChange={setEcheance} />
                  </div>
                  <div className="col-6">
                    <Etiquettes label="Critères de réussite" valeurs={criteres} onChange={setCriteres} />
                  </div>
                  <div className="col-6">
                    <RadioGroup className="champ choix-pastilles" value={priorite} onChange={setPriorite} orientation="horizontal">
                      <Label className="legende">Priorité</Label>
                      <div className="pastilles">
                        {PRIORITES.map((p) => (
                          <Radio key={p.id} value={p.id} className="pastille-choix">
                            {p.libelle}
                          </Radio>
                        ))}
                      </div>
                    </RadioGroup>
                  </div>
                </div>
                <details className="volet-avance">
                  <summary>
                    Réglages avancés{" "}
                    <span className="attenue petit">
                      ·{" "}
                      {avances
                        ? `${avances} réglage${avances > 1 ? "s" : ""} défini${avances > 1 ? "s" : ""}`
                        : "modèle choisi par le routeur, sans plafond propre, aucune validation"}
                    </span>
                  </summary>
                  <div className="grille-12">
                    <div className="col-4">
                      <Liste
                        label="Niveau de modèle"
                        options={[{ id: AUCUN, libelle: "Automatique (défaut)" }, ...niveaux.map((n) => ({ id: n, libelle: n }))]}
                        valeur={niveau}
                        onChange={setNiveau}
                      />
                    </div>
                    <div className="col-4">
                      <ChampTexte
                        label="Budget de la carte"
                        aide={budgetInvalide ? "Un montant positif, par exemple 0,50." : "Vide : sans plafond propre."}
                        valeur={budget}
                        onChange={setBudget}
                      />
                    </div>
                    <div className="col-4">
                      <Liste label="Validation avant « Terminé »" options={VALIDATIONS} valeur={validation} onChange={setValidation} />
                    </div>
                    <div className="col-12">
                      <Etiquettes
                        label="Sources à consulter"
                        aide="Adresses ou documents ajoutés aux consignes."
                        valeurs={sources}
                        onChange={setSources}
                      />
                    </div>
                  </div>
                </details>
                {erreur ? <MessageErreur message={erreur} /> : null}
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
