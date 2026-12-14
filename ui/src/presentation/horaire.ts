// Horaire en clair <-> expression cron (refonte des formulaires).
// Seule la forme « minute heure * * jours » se saisit en clair ; toute autre expression reste
// modifiable en cron brut, et decrireCron() la recopie telle quelle.

export const JOURS = [
  { id: "mon", court: "L", long: "lundi" },
  { id: "tue", court: "M", long: "mardi" },
  { id: "wed", court: "M", long: "mercredi" },
  { id: "thu", court: "J", long: "jeudi" },
  { id: "fri", court: "V", long: "vendredi" },
  { id: "sat", court: "S", long: "samedi" },
  { id: "sun", court: "D", long: "dimanche" },
] as const;

export type Jour = (typeof JOURS)[number]["id"];
export type HoraireSimple = { jours: Jour[]; heure: number; minute: number };

const ORDRE: Jour[] = JOURS.map((j) => j.id);
// cron : 0 et 7 = dimanche, 1 = lundi.
const PAR_NUMERO: Record<string, Jour> = { "0": "sun", "1": "mon", "2": "tue", "3": "wed", "4": "thu", "5": "fri", "6": "sat", "7": "sun" };

function jourDe(t: string): Jour | null {
  const x = t.trim().toLowerCase().slice(0, 3);
  if (x in PAR_NUMERO) return PAR_NUMERO[x]!;
  return (ORDRE as string[]).includes(x) ? (x as Jour) : null;
}

function joursDe(champ: string): Jour[] | null {
  if (champ === "*") return [...ORDRE];
  const jours = new Set<Jour>();
  for (const morceau of champ.split(",")) {
    const [a, b, ...reste] = morceau.split("-");
    if (reste.length || a === undefined) return null;
    const debut = jourDe(a);
    if (!debut) return null;
    if (b === undefined) {
      jours.add(debut);
      continue;
    }
    const fin = jourDe(b);
    if (!fin) return null;
    // Comme cron : dimanche = 0, donc une plage ne commence qu'à lui (« sun-tue »).
    const vers = (j: Jour) => (j === "sun" ? 0 : ORDRE.indexOf(j) + 1);
    const a0 = vers(debut);
    const b0 = fin === "sun" && b !== "7" ? 0 : vers(fin) || 7;
    if (a0 > b0) return null;
    for (let n = a0; n <= b0; n++) jours.add(n === 0 || n === 7 ? "sun" : ORDRE[n - 1]!);
  }
  return ORDRE.filter((j) => jours.has(j));
}

function entier(t: string, max: number): number | null {
  if (!/^\d{1,2}$/.test(t)) return null;
  const n = Number(t);
  return n <= max ? n : null;
}

/** Lit une expression cron simple ; null si elle ne se dit pas en jours + heure. */
export function lireCron(cron: string): HoraireSimple | null {
  const champs = cron.trim().split(/\s+/);
  if (champs.length !== 5) return null;
  const [m, h, jm, mois, js] = champs as [string, string, string, string, string];
  if (jm !== "*" || mois !== "*") return null;
  const minute = entier(m, 59);
  const heure = entier(h, 23);
  const jours = joursDe(js);
  if (minute === null || heure === null || !jours?.length) return null;
  return { jours, heure, minute };
}

function plages(jours: Jour[]): string {
  const idx = ORDRE.map((j) => jours.includes(j));
  const morceaux: string[] = [];
  for (let i = 0; i < 7; i++) {
    if (!idx[i]) continue;
    let fin = i;
    // Le dimanche vaut 0 pour cron : une plage « fri-sun » serait refusée, il reste à part.
    while (fin + 1 < 6 && idx[fin + 1]) fin++;
    morceaux.push(fin - i >= 2 ? `${ORDRE[i]}-${ORDRE[fin]}` : ORDRE.slice(i, fin + 1).join(","));
    i = fin;
  }
  return morceaux.join(",");
}

export function ecrireCron(h: HoraireSimple): string {
  const selection = h.jours.length === 0 ? (["mon"] as Jour[]) : h.jours;
  const jours = selection.length === 7 ? "*" : plages(selection);
  return `${h.minute} ${h.heure} * * ${jours}`;
}

function heureLisible(heure: number, minute: number): string {
  return minute ? `${heure} h ${String(minute).padStart(2, "0")}` : `${heure} h`;
}

function joursLisibles(jours: Jour[]): string {
  const ens = new Set(jours);
  if (ens.size === 0) return "Aucun jour";
  if (ens.size === 7) return "Tous les jours";
  const ouvres: Jour[] = ["mon", "tue", "wed", "thu", "fri"];
  if (ens.size === 5 && ouvres.every((j) => ens.has(j))) return "Du lundi au vendredi";
  if (ens.size === 2 && ens.has("sat") && ens.has("sun")) return "Le samedi et le dimanche";
  const ordonnes = ORDRE.filter((j) => ens.has(j));
  const noms = JOURS.filter((j) => ens.has(j.id)).map((j) => j.long);
  // Plage continue d'au moins trois jours : « du mardi au jeudi ».
  const idx = noms.length >= 3 ? ORDRE.indexOf(ordonnes[0]!) : -1;
  const tranche = idx >= 0 ? ORDRE.slice(idx, idx + noms.length) : [];
  if (tranche.length === noms.length && tranche.every((j) => ens.has(j))) {
    return `Du ${noms[0]} au ${noms.at(-1)}`;
  }
  if (noms.length === 1) return `Le ${noms[0]}`;
  const debut = noms.slice(0, -1).map((n, i) => (i ? `le ${n}` : `Le ${n}`)).join(", ");
  return `${debut} et le ${noms.at(-1)}`;
}

/** Phrase en français courant ; l'expression brute si elle n'a pas de forme simple. */
export function decrireCron(cron: string, fuseau?: string | null): string {
  const h = lireCron(cron);
  const suffixe = fuseau ? ` (${fuseauLisible(fuseau)})` : "";
  if (!h) return `Selon l'expression cron « ${cron.trim()} »${suffixe}`;
  return `${joursLisibles(h.jours)} à ${heureLisible(h.heure, h.minute)}${suffixe}`;
}

export function fuseauLisible(fuseau: string): string {
  if (fuseau === "Europe/Paris") return "heure de Paris";
  const ville = fuseau.split("/").pop()?.replace(/_/g, " ");
  return ville ? `heure de ${ville}` : fuseau;
}

/** « 6h », « 30m », « 2j », « 1sem » -> phrase ; l'entrée telle quelle sinon. */
export function decrireDuree(duree: string): string {
  const m = /^\s*(\d+)\s*(s|m|h|j|d|sem|w)\s*$/i.exec(duree);
  if (!m) return duree;
  const n = Number(m[1]!);
  const unite = m[2]!.toLowerCase();
  const nom =
    unite === "s"
      ? "seconde"
      : unite === "m"
        ? "minute"
        : unite === "h"
          ? "heure"
          : unite === "sem" || unite === "w"
            ? "semaine"
            : "jour";
  return `${n} ${nom}${n > 1 ? "s" : ""}`;
}
