// Réglages du dialogue vocal (interface.yaml, section voix, ADR 0074) : serveur de transcription
// local, langue, lecture automatique, voix et vitesse de lecture, avec un essai d'écoute.

import { useEffect, useState } from "react";
import { Button, Checkbox, Group, Input, Label, NumberField, Text } from "react-aria-components";
import type { ReglagesVoix as Reglages } from "../api";
import { lire, modeDictee, REGLAGES_VOIX_DEFAUT, syntheseDisponible, voixDisponibles } from "../voix";
import { ChampTexte, Liste } from "./Champs";

const AUTO = "__auto__";

export function ReglagesVoix({ valeurs, onChange }: { valeurs?: Reglages; onChange: (v: Reglages) => void }) {
  const v = valeurs ?? REGLAGES_VOIX_DEFAUT;
  const [voix, setVoix] = useState<SpeechSynthesisVoice[]>([]);
  useEffect(() => {
    void voixDisponibles(v.langue).then(setVoix);
  }, [v.langue]);
  const mode = modeDictee(v);

  return (
    <section aria-labelledby="titre-voix" className="carte-surface">
      <h2 id="titre-voix">Voix</h2>
      <p className="petit attenue">
        Dictée de vos demandes et lecture des réponses à voix haute. La lecture utilise les voix installées sur
        votre système. La dictée passe par un serveur Whisper local (par exemple whisper.cpp) ; sans lui, par la
        reconnaissance du navigateur quand il en a une, qui peut envoyer le son à son éditeur.
      </p>
      <p className="petit">
        Dictée ici :{" "}
        {mode === "serveur"
          ? "serveur Whisper local."
          : mode === "navigateur"
            ? "reconnaissance du navigateur."
            : "indisponible (réglez un serveur Whisper local)."}{" "}
        Lecture : {syntheseDisponible() ? `${voix.length} voix disponible${voix.length > 1 ? "s" : ""}.` : "indisponible."}
      </p>
      <ChampTexte
        label="Serveur de transcription"
        aide="Par exemple http://127.0.0.1:8178/inference pour « whisper-server -m ggml-small.bin --port 8178 » ; vide : reconnaissance du navigateur."
        valeur={v.transcription_adresse ?? ""}
        onChange={(t) => onChange({ ...v, transcription_adresse: t.trim() || null })}
      />
      <Liste
        label="Format du serveur"
        options={[
          { id: "whisper.cpp", libelle: "whisper.cpp (/inference)" },
          { id: "openai", libelle: "Compatible OpenAI (/v1/audio/transcriptions)" },
        ]}
        valeur={v.transcription_format}
        onChange={(f) => onChange({ ...v, transcription_format: f as Reglages["transcription_format"] })}
      />
      <ChampTexte label="Langue parlée" aide="Code ISO, par exemple fr." valeur={v.langue} onChange={(langue) => onChange({ ...v, langue })} />
      {syntheseDisponible() ? (
        <>
          <Liste
            label="Voix de lecture"
            options={[{ id: AUTO, libelle: "Automatique" }, ...voix.map((x) => ({ id: x.name, libelle: `${x.name}${x.localService ? "" : " (en ligne)"}` }))]}
            valeur={v.voix ?? AUTO}
            onChange={(nom) => onChange({ ...v, voix: nom === AUTO ? null : nom })}
          />
          <NumberField
            className="champ"
            minValue={0.5}
            maxValue={2}
            step={0.1}
            value={v.vitesse}
            onChange={(x) => onChange({ ...v, vitesse: Number.isNaN(x) ? 1 : x })}
            formatOptions={{ maximumFractionDigits: 1 }}
          >
            <Label>Vitesse de lecture</Label>
            <Group className="groupe-nombre">
              <Button slot="decrement" className="bouton secondaire" aria-label="Diminuer">
                −
              </Button>
              <Input />
              <Button slot="increment" className="bouton secondaire" aria-label="Augmenter">
                +
              </Button>
            </Group>
            <Text slot="description">1 = vitesse normale</Text>
          </NumberField>
          <Checkbox className="case" isSelected={v.lecture_auto} onChange={(lecture_auto) => onChange({ ...v, lecture_auto })}>
            <span className="case-boite" aria-hidden="true" />
            <span>Mode conversation par défaut (réponses lues dès qu'elles arrivent)</span>
          </Checkbox>
          <div className="actions">
            <Button className="bouton secondaire" onPress={() => void lire("Bonjour, je suis Estran. Voici ma voix.", v)}>
              Écouter un essai
            </Button>
          </div>
        </>
      ) : null}
    </section>
  );
}
