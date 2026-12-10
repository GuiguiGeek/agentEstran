// Détail d'une boucle (EF-VIS-03, EF-TDB-04) : cascade dépliable des spans d'une trace, avec
// la position et la durée de chacun et tous ses attributs (secrets déjà masqués, ET-SEC-02).
// Arbre de <details> natifs : dépliables au clavier, annoncés par les lecteurs d'écran.

import { useEffect, useMemo, useState } from "react";
import { api, dateLisible } from "../../api";
import type { SpanTrace, Trace } from "../../api";
import { duree } from "./Chronologie";
import { MessageErreur } from "../../composants/Erreur";

type Noeud = SpanTrace & { enfants: Noeud[] };

function arbre(spans: SpanTrace[]): Noeud[] {
  const noeuds = new Map(spans.map((s) => [s.id, { ...s, enfants: [] as Noeud[] }]));
  const racines: Noeud[] = [];
  for (const n of noeuds.values()) {
    const parent = n.parent ? noeuds.get(n.parent) : undefined;
    (parent ? parent.enfants : racines).push(n);
  }
  return racines;
}

export function VueTrace({ id }: { id: string }) {
  const [trace, setTrace] = useState<Trace | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  useEffect(() => {
    let actif = true;
    setTrace(null);
    api
      .trace(id)
      .then((t) => actif && setTrace(t))
      .catch((e: Error) => actif && setErreur(e.message));
    return () => {
      actif = false;
    };
  }, [id]);

  const { racines, t0, total } = useMemo(() => {
    const spans = trace?.spans ?? [];
    const debuts = spans.map((s) => new Date(s.debut).getTime());
    const fins = spans.map((s) => new Date(s.debut).getTime() + s.duree_ms);
    const t0_ = Math.min(...debuts);
    return { racines: arbre(spans), t0: t0_, total: Math.max(1, Math.max(...fins) - t0_) };
  }, [trace]);

  return (
    <>
      <p>
        <a href="#/observation/chronologie">Retour à la chronologie</a>
      </p>
      {erreur ? (
        <MessageErreur message={erreur} />
      ) : !trace ? (
        <p>Chargement de la trace…</p>
      ) : (
        <>
          <p role="status">
            Trace <code className="coupable">{trace.trace}</code> : {trace.spans.length} opérations sur {duree(total)}, depuis le{" "}
            {dateLisible(trace.spans[0]?.debut)}.
          </p>
          <ul className="cascade">
            {racines.map((n) => (
              <Branche key={n.id} noeud={n} t0={t0} total={total} profondeur={0} />
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function Branche({ noeud, t0, total, profondeur }: { noeud: Noeud; t0: number; total: number; profondeur: number }) {
  const decalage = ((new Date(noeud.debut).getTime() - t0) / total) * 100;
  const largeur = Math.max(0.5, (noeud.duree_ms / total) * 100);
  const attributs = Object.entries(noeud.attributs).filter(
    ([c]) => !["agent", "projet", "carte", "boucle", "tour"].includes(c),
  );
  return (
    <li>
      <details open={profondeur < 2}>
        <summary>
          <span className="cascade-nom">
            {noeud.nom}
            {noeud.statut === "erreur" ? <span className="pastille erreur petit"> Erreur</span> : null}
          </span>
          <span className="cascade-duree petit">
            {duree(noeud.duree_ms)}
            <span className="visuellement-cache">, commence {duree(new Date(noeud.debut).getTime() - t0)} après le début</span>
          </span>
          <span className="cascade-piste" aria-hidden="true">
            <span
              className={`cascade-barre${noeud.statut === "erreur" ? " erreur" : ""}`}
              style={{ marginInlineStart: `${Math.min(99.5, decalage)}%`, width: `${Math.min(100 - decalage, largeur)}%` }}
            />
          </span>
        </summary>
        <dl className="details petit">
          <div>
            <dt>Module</dt>
            <dd>{noeud.module}</dd>
          </div>
          <div>
            <dt>Début</dt>
            <dd>{dateLisible(noeud.debut)}</dd>
          </div>
          {noeud.carte ? (
            <div>
              <dt>Carte</dt>
              <dd>{noeud.carte}</dd>
            </div>
          ) : null}
          {attributs.map(([cle, valeur]) => (
            <div key={cle}>
              <dt>{cle}</dt>
              <dd className="cascade-valeur">{typeof valeur === "string" ? valeur : JSON.stringify(valeur)}</dd>
            </div>
          ))}
        </dl>
        {noeud.enfants.length ? (
          <ul className="cascade">
            {noeud.enfants.map((e) => (
              <Branche key={e.id} noeud={e} t0={t0} total={total} profondeur={profondeur + 1} />
            ))}
          </ul>
        ) : null}
      </details>
    </li>
  );
}
