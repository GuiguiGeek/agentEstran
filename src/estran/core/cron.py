"""Expressions cron à cinq champs (étape 4.6, ADR 0026 ; EF-PLA-01).

Syntaxe reconnue, celle de cron (Vixie) :

- cinq champs : minute (0-59), heure (0-23), jour du mois (1-31), mois (1-12 ou ``jan`` à
  ``dec``), jour de la semaine (0-7, 0 et 7 = dimanche, ou ``sun`` à ``sat``) ;
- dans chaque champ : ``*``, une valeur, un intervalle ``a-b``, un pas ``*/n``, ``a-b/n`` ou
  ``a/n``, et des listes séparées par des virgules ;
- raccourcis : ``@yearly`` (``@annually``), ``@monthly``, ``@weekly``, ``@daily``
  (``@midnight``) et ``@hourly`` ;
- quand le jour du mois **et** le jour de la semaine sont restreints, l'un ou l'autre suffit.

Les heures sont celles d'un fuseau nommé (``Europe/Paris``) ou, par défaut, de la machine.
Au passage à l'heure d'été, une échéance tombée dans l'heure sautée est tenue une heure plus
tard ; au passage à l'heure d'hiver, l'heure répétée ne déclenche qu'une fois.

Aucune dépendance : le calcul tient en quelques dizaines de lignes, et une bibliothèque de
plus serait une surface d'attaque de plus (ADR 0026).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from estran.interfaces.erreurs import ErreurConfiguration

__all__ = ["ExpressionCron", "fuseau"]

_RACCOURCIS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}
_MOIS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_JOURS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
_NOMS: tuple[dict[str, int], ...] = (
    {},
    {},
    {},
    {nom: i + 1 for i, nom in enumerate(_MOIS)},
    {nom: i for i, nom in enumerate(_JOURS)},
)
_BORNES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_CHAMPS = ("minute", "heure", "jour du mois", "mois", "jour de la semaine")
#: Au-delà, l'expression ne peut pas se produire (31 février) : on arrête de chercher.
_HORIZON = timedelta(days=366 * 5)


def fuseau(nom: str | None) -> tzinfo | None:
    """Fuseau nommé, ou ``None`` pour l'heure de la machine."""
    if not nom:
        return None
    try:
        return ZoneInfo(nom)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ErreurConfiguration(f"Fuseau horaire inconnu : {nom}.") from exc


def _valeur(texte: str, rang: int) -> int:
    texte = texte.strip().lower()
    if texte in _NOMS[rang]:
        return _NOMS[rang][texte]
    if not texte.isdigit():
        raise ValueError(f"valeur « {texte} » invalide")
    return int(texte)


def _champ(texte: str, rang: int) -> frozenset[int]:
    bas, haut = _BORNES[rang]
    valeurs: set[int] = set()
    for morceau in texte.split(","):
        base, _, pas_texte = morceau.partition("/")
        pas = 1
        if pas_texte:
            if not pas_texte.isdigit() or int(pas_texte) < 1:
                raise ValueError(f"pas « {pas_texte} » invalide")
            pas = int(pas_texte)
        if base == "*":
            debut, fin = bas, haut
        elif "-" in base:
            a, b = base.split("-", 1)
            debut, fin = _valeur(a, rang), _valeur(b, rang)
        else:
            debut = _valeur(base, rang)
            fin = haut if pas_texte else debut
        if not (bas <= debut <= haut and bas <= fin <= haut) or debut > fin:
            raise ValueError(f"« {morceau} » hors de {bas}-{haut}")
        valeurs.update(range(debut, fin + 1, pas))
    if rang == 4 and 7 in valeurs:  # 7 = dimanche, comme 0
        valeurs = (valeurs - {7}) | {0}
    return frozenset(valeurs)


@dataclass(frozen=True)
class ExpressionCron:
    """Expression cron analysée ; :meth:`suivante` donne la prochaine échéance."""

    texte: str
    minutes: frozenset[int]
    heures: frozenset[int]
    jours: frozenset[int]
    mois: frozenset[int]
    jours_semaine: frozenset[int]
    jour_restreint: bool
    semaine_restreinte: bool

    @classmethod
    def analyser(cls, texte: str) -> ExpressionCron:
        brut = texte.strip()
        champs = _RACCOURCIS.get(brut.lower(), brut).split()
        if len(champs) != 5:
            raise ErreurConfiguration(
                f"Expression cron « {texte} » : cinq champs attendus "
                "(minute heure jour mois jour-de-semaine), ou un raccourci comme @daily."
            )
        ensembles: list[frozenset[int]] = []
        for rang, champ in enumerate(champs):
            try:
                ensembles.append(_champ(champ, rang))
            except ValueError as exc:
                raise ErreurConfiguration(
                    f"Expression cron « {texte} », champ {_CHAMPS[rang]} : {exc}."
                ) from exc
        minutes, heures, jours, mois, jours_semaine = ensembles
        return cls(
            brut, minutes, heures, jours, mois, jours_semaine,
            jour_restreint=not champs[2].startswith("*"),
            semaine_restreinte=not champs[4].startswith("*"),
        )  # fmt: skip

    def _jour_convient(self, jour: datetime) -> bool:
        dans_mois = jour.day in self.jours
        # isoweekday : lundi = 1 … dimanche = 7 ; cron : dimanche = 0.
        dans_semaine = jour.isoweekday() % 7 in self.jours_semaine
        if self.jour_restreint and self.semaine_restreinte:
            return dans_mois or dans_semaine
        return dans_mois and dans_semaine

    def _suivante_murale(self, depart: datetime) -> datetime | None:
        """Première heure murale (sans fuseau) ≥ ``depart`` qui convient."""
        t = depart.replace(second=0, microsecond=0)
        limite = t + _HORIZON
        while t <= limite:
            if t.month not in self.mois:
                annee, mois = (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)
                t = t.replace(year=annee, month=mois, day=1, hour=0, minute=0)
                continue
            if not self._jour_convient(t):
                t = (t + timedelta(days=1)).replace(hour=0, minute=0)
                continue
            if t.hour not in self.heures:
                t = (t + timedelta(hours=1)).replace(minute=0)
                continue
            if t.minute not in self.minutes:
                t += timedelta(minutes=1)
                continue
            return t
        return None

    def suivante(self, apres: datetime, zone: tzinfo | None = None) -> datetime | None:
        """Prochaine échéance strictement après ``apres`` (UTC), ou ``None`` si jamais."""
        if apres.tzinfo is None:
            raise ValueError("« apres » doit porter un fuseau horaire.")
        murale = _vers_murale(apres, zone) + timedelta(minutes=1)
        murale = murale.replace(second=0, microsecond=0)
        for _ in range(10_000):
            candidate = self._suivante_murale(murale)
            if candidate is None:
                return None
            instant = _depuis_murale(candidate, zone)
            if instant > apres:
                return instant
            # Heure répétée (passage à l'heure d'hiver) : déjà passée, on continue.
            murale = candidate + timedelta(minutes=1)
        return None

    def occurrences(self, debut: datetime, fin: datetime, zone: tzinfo | None = None,
                    plafond: int = 50_000) -> int:  # fmt: skip
        """Nombre d'échéances dans ``]debut, fin]``, borné à ``plafond``."""
        compte = 0
        instant: datetime | None = debut
        while compte < plafond:
            instant = self.suivante(instant, zone) if instant is not None else None
            if instant is None or instant > fin:
                break
            compte += 1
        return compte


def _vers_murale(instant: datetime, zone: tzinfo | None) -> datetime:
    local = instant.astimezone(zone) if zone is not None else instant.astimezone()
    return local.replace(tzinfo=None)


def _depuis_murale(murale: datetime, zone: tzinfo | None) -> datetime:
    """Instant UTC d'une heure murale.

    ``fold=0`` : une heure répétée prend sa première occurrence ; une heure sautée garde le
    décalage d'avant le saut, donc tombe une heure plus tard en heure d'été (02:30 → 03:30).
    """
    if zone is not None:
        return murale.replace(tzinfo=zone, fold=0).astimezone(UTC)
    return murale.astimezone().astimezone(UTC)  # heure de la machine (mktime)
