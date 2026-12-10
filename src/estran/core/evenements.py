"""Événements et spans du noyau (ET-CTR-04, ET-OBS-01, EF-MON-01 à 03).

Trois façons d'émettre, de la plus automatique à la plus manuelle :

- :func:`instrumenter` enveloppe une implémentation de contrat : chacune de ses opérations
  émet un span ``<module>.<opération>`` sans une ligne de code dans l'implémentation
  (ET-CTR-04). Le superviseur l'applique aux modules qu'il charge ;
- le décorateur :func:`tracer` fait de même pour une fonction ou une coroutine ;
- :func:`span` (gestionnaire de contexte) et :func:`signaler` (événement ponctuel) pour la
  boucle elle-même, qui ouvre les spans ``boucle`` et ``tour``.

L'imbrication (EF-MON-02) suit le contexte d'exécution : un span ouvert pendant un autre
devient son enfant, y compris à travers les ``await`` et dans les tâches asyncio créées
depuis ce span. :func:`contexte` pose les attributs communs (agent, projet, carte, boucle,
tour) recopiés sur tous les spans ouverts dessous.

Les spans partent sur un :class:`BusEvenements` qui les masque (ET-SEC-02) puis les remet à
chaque :class:`~estran.interfaces.PuitsEvenements` branché. Un puits ne bloque jamais
(file bornée, ET-OBS-02) et une erreur de puits n'atteint jamais l'appelant (EF-MON-03).
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, TypeVar, cast

from estran.core.masquage import Masqueur
from estran.interfaces.communication import PuitsEvenements
from estran.interfaces.types import Evenement, StatutEvenement, nouvel_id_span, nouvel_id_trace

F = TypeVar("F", bound=Callable[..., Any])

#: Attributs de contexte recopiés sur chaque span (ET-OBS-01).
CLES_CONTEXTE = ("agent", "projet", "carte", "boucle", "tour")

#: Longueur maximale du message d'erreur gardé dans un span.
LONGUEUR_MESSAGE_ERREUR = 500

# Conventions sémantiques GenAI d'OpenTelemetry pour les appels de modèles (ET-OBS-01).
GENAI_OPERATION = "gen_ai.operation.name"
GENAI_FOURNISSEUR = "gen_ai.provider.name"
GENAI_MODELE_DEMANDE = "gen_ai.request.model"
GENAI_MODELE_REPONSE = "gen_ai.response.model"
GENAI_TOKENS_ENTREE = "gen_ai.usage.input_tokens"
GENAI_TOKENS_SORTIE = "gen_ai.usage.output_tokens"
GENAI_TOKENS_CACHE = "gen_ai.usage.cache_read.input_tokens"
#: Le coût n'a pas de convention OpenTelemetry : attribut propre à Estran.
ESTRAN_COUT = "estran.cout"


def maintenant() -> datetime:
    return datetime.now(UTC)


# --- Bus -------------------------------------------------------------------------------


class BusEvenements:
    """Masque puis diffuse les événements aux puits branchés, sans jamais bloquer.

    Un puits qui lève une exception est ignoré pour cet événement et compté dans
    :attr:`erreurs_puits` : la télémétrie ne doit pas faire tomber l'opération observée.
    """

    def __init__(
        self,
        masqueur: Masqueur | None = None,
        *,
        discretes: Iterable[str] = (),
        seuil_lent_ms: float = 250.0,
    ) -> None:
        self.masqueur = masqueur or Masqueur()
        self._puits: tuple[PuitsEvenements, ...] = ()
        self._verrou = threading.Lock()
        self.erreurs_puits = 0
        #: Opérations banales (``kanban.lister``…) émises seulement en erreur ou si lentes.
        self.discretes = frozenset(discretes)
        self.seuil_lent_ms = seuil_lent_ms
        #: Spans discrets écartés depuis le lancement (visibles dans l'état du superviseur).
        self.ecartes = 0

    def _banal(self, evenement: Evenement) -> bool:
        if evenement.nom not in self.discretes or evenement.statut is not StatutEvenement.OK:
            return False
        fin = evenement.fin or evenement.debut
        duree_ms = (fin - evenement.debut).total_seconds() * 1000
        return duree_ms < self.seuil_lent_ms

    @property
    def puits(self) -> tuple[PuitsEvenements, ...]:
        return self._puits

    def brancher(self, puits: PuitsEvenements) -> None:
        with self._verrou:
            if puits not in self._puits:
                self._puits = (*self._puits, puits)

    def debrancher(self, puits: PuitsEvenements) -> None:
        with self._verrou:
            self._puits = tuple(p for p in self._puits if p is not puits)

    def emettre(self, evenement: Evenement) -> None:
        puits = self._puits  # instantané : un branchement concurrent ne gêne pas la boucle
        if not puits:
            return
        if self.discretes and self._banal(evenement):
            self.ecartes += 1
            return
        masque = evenement.model_copy(
            update={"attributs": self.masqueur.valeur(evenement.attributs)}
        )
        for p in puits:
            try:
                p.recevoir(masque)
            except Exception:
                self.erreurs_puits += 1

    async def vider(self) -> None:
        """Demande à chaque puits d'écrire ce qu'il a en file (arrêt propre, tests)."""
        for p in self._puits:
            try:
                await p.vider()
            except Exception:
                self.erreurs_puits += 1


_bus: BusEvenements = BusEvenements()


def bus() -> BusEvenements:
    """Bus du processus, utilisé par défaut par :func:`span`, :func:`tracer`…"""
    return _bus


def bus_du_processus(telemetrie: Any) -> BusEvenements:
    """Bus d'un processus (superviseur, agent, sous-agent) réglé par ``telemetrie:``."""
    return BusEvenements(
        discretes=telemetrie.operations_discretes,
        seuil_lent_ms=telemetrie.seuil_lecture_lente_ms,
    )


def definir_bus(nouveau: BusEvenements) -> BusEvenements:
    """Remplace le bus du processus et rend l'ancien (superviseur, tests)."""
    global _bus
    ancien, _bus = _bus, nouveau
    return ancien


# --- Contexte de trace -----------------------------------------------------------------


@dataclass(frozen=True)
class _SpanCourant:
    id_trace: str
    id_span: str


_span_courant: ContextVar[_SpanCourant | None] = ContextVar("estran_span_courant", default=None)
_attributs_contexte: ContextVar[Mapping[str, Any]] = ContextVar(
    "estran_attributs_contexte", default=MappingProxyType({})
)


def trace_courante() -> tuple[str, str] | None:
    """``(id_trace, id_span)`` du span en cours, pour relier un journal à sa trace."""
    courant = _span_courant.get()
    return None if courant is None else (courant.id_trace, courant.id_span)


def attributs_contexte() -> Mapping[str, Any]:
    """Attributs de contexte en vigueur (agent, projet, carte, boucle, tour…)."""
    return _attributs_contexte.get()


@contextmanager
def contexte(**valeurs: Any) -> Iterator[None]:
    """Pose des attributs communs à tous les spans ouverts dessous.

    Une valeur ``None`` retire l'attribut. Exemple : ``with contexte(agent="principal",
    projet=projet.id, carte=carte.id):``.
    """
    fusion = dict(_attributs_contexte.get())
    for cle, valeur in valeurs.items():
        if valeur is None:
            fusion.pop(cle, None)
        else:
            fusion[cle] = valeur
    jeton = _attributs_contexte.set(MappingProxyType(fusion))
    try:
        yield
    finally:
        _attributs_contexte.reset(jeton)


# --- Spans -----------------------------------------------------------------------------


class Span:
    """Poignée d'un span en cours : permet d'ajouter des attributs avant sa clôture."""

    __slots__ = ("attributs", "debut", "id_parent", "id_span", "id_trace", "module", "nom")

    def __init__(
        self, nom: str, module: str, id_trace: str, id_parent: str | None, attributs: dict[str, Any]
    ) -> None:
        self.nom = nom
        self.module = module
        self.id_trace = id_trace
        self.id_parent = id_parent
        self.attributs = attributs
        self.debut = maintenant()
        self.id_span = nouvel_id_span()

    def definir(self, **attributs: Any) -> None:
        self.attributs.update(attributs)

    def clore(self, statut: StatutEvenement) -> Evenement:
        return Evenement(
            id_trace=self.id_trace,
            id_span=self.id_span,
            id_parent=self.id_parent,
            module=self.module,
            nom=self.nom,
            debut=self.debut,
            fin=maintenant(),
            attributs=self.attributs,
            statut=statut,
        )


def _nom_complet(nom: str, module: str | None) -> tuple[str, str]:
    """Applique la règle ``<module>.<opération>`` (ET-OBS-01)."""
    if module is None:
        if "." not in nom:
            raise ValueError(f"Nom de span sans module : {nom!r}. Attendu : <module>.<opération>.")
        module = nom.split(".", 1)[0]
    elif not nom.startswith(f"{module}."):
        nom = f"{module}.{nom}"
    return nom, module


def _decrire_erreur(span_: Span, exc: BaseException) -> StatutEvenement:
    span_.attributs["erreur.type"] = type(exc).__qualname__
    message = str(exc)
    if message:
        span_.attributs["erreur.message"] = message[:LONGUEUR_MESSAGE_ERREUR]
    if isinstance(exc, asyncio.CancelledError | KeyboardInterrupt):
        return StatutEvenement.ANNULE
    return StatutEvenement.ERREUR


@contextmanager
def span(
    nom: str,
    *,
    module: str | None = None,
    bus_cible: BusEvenements | None = None,
    **attributs: Any,
) -> Iterator[Span]:
    """Ouvre un span, enfant du span en cours, émis à sa clôture même en cas d'erreur.

    Une exception est notée (``statut``, ``erreur.type``, ``erreur.message``) puis propagée
    sans changement. Une annulation asyncio donne le statut ``annule``.
    """
    nom, module = _nom_complet(nom, module)
    parent = _span_courant.get()
    poignee = Span(
        nom=nom,
        module=module,
        id_trace=parent.id_trace if parent else nouvel_id_trace(),
        id_parent=parent.id_span if parent else None,
        attributs={**_attributs_contexte.get(), **attributs},
    )
    jeton = _span_courant.set(_SpanCourant(poignee.id_trace, poignee.id_span))
    statut = StatutEvenement.OK
    try:
        yield poignee
    except BaseException as exc:
        statut = _decrire_erreur(poignee, exc)
        raise
    finally:
        _span_courant.reset(jeton)
        (bus_cible or _bus).emettre(poignee.clore(statut))


def signaler(
    nom: str,
    *,
    module: str | None = None,
    statut: StatutEvenement = StatutEvenement.OK,
    bus_cible: BusEvenements | None = None,
    **attributs: Any,
) -> None:
    """Émet un événement ponctuel (``fin == debut``), rattaché au span en cours."""
    nom, module = _nom_complet(nom, module)
    parent = _span_courant.get()
    instant = maintenant()
    (bus_cible or _bus).emettre(
        Evenement(
            id_trace=parent.id_trace if parent else nouvel_id_trace(),
            id_parent=parent.id_span if parent else None,
            module=module,
            nom=nom,
            debut=instant,
            fin=instant,
            attributs={**_attributs_contexte.get(), **attributs},
            statut=statut,
        )
    )


def attributs_appel_modele(
    *,
    modele: str,
    fournisseur: str | None = None,
    operation: str = "chat",
    modele_reponse: str | None = None,
    tokens_entree: int | None = None,
    tokens_sortie: int | None = None,
    tokens_cache: int | None = None,
    cout: float | None = None,
) -> dict[str, Any]:
    """Attributs d'un appel de modèle selon les conventions GenAI (EF-MON-01)."""
    valeurs: dict[str, Any] = {
        GENAI_OPERATION: operation,
        GENAI_FOURNISSEUR: fournisseur,
        GENAI_MODELE_DEMANDE: modele,
        GENAI_MODELE_REPONSE: modele_reponse,
        GENAI_TOKENS_ENTREE: tokens_entree,
        GENAI_TOKENS_SORTIE: tokens_sortie,
        GENAI_TOKENS_CACHE: tokens_cache,
        ESTRAN_COUT: cout,
    }
    return {cle: v for cle, v in valeurs.items() if v is not None}


# --- Décorateur et instrumentation automatique -----------------------------------------


def module_de(fonction: Callable[..., Any]) -> str:
    """Devine le module Estran d'une fonction : ``estran.modules.rag.x`` donne ``rag``."""
    parties = (fonction.__module__ or "inconnu").split(".")
    if parties[:2] == ["estran", "modules"] and len(parties) > 2:
        return parties[2]
    return parties[-1]


def tracer(nom: str | None = None, *, module: str | None = None) -> Callable[[F], F]:
    """Décorateur commun : chaque appel de la fonction émet un span (ET-CTR-04).

    Fonctionne sur les fonctions et les coroutines. Les générateurs sont rendus tels quels :
    leur durée de vie ne correspond pas à une opération.
    """

    def decorer(fonction: F) -> F:
        if inspect.isgeneratorfunction(fonction) or inspect.isasyncgenfunction(fonction):
            return fonction
        if nom is None:
            nom_span, mod = _nom_complet(fonction.__name__, module or module_de(fonction))
        else:
            nom_span, mod = _nom_complet(nom, module)

        if inspect.iscoroutinefunction(fonction):

            @functools.wraps(fonction)
            async def asynchrone(*args: Any, **kwargs: Any) -> Any:
                with span(nom_span, module=mod):
                    return await fonction(*args, **kwargs)

            return cast(F, asynchrone)

        @functools.wraps(fonction)
        def synchrone(*args: Any, **kwargs: Any) -> Any:
            with span(nom_span, module=mod):
                return fonction(*args, **kwargs)

        return cast(F, synchrone)

    return decorer


def operations(protocole: type[Any]) -> list[str]:
    """Opérations publiques déclarées par un contrat."""
    return sorted(n for n, v in vars(protocole).items() if not n.startswith("_") and callable(v))


class _Instrumente:
    """Mandataire qui ouvre un span autour de chaque opération du contrat."""

    def __init__(self, cible: Any, noms: frozenset[str], module: str) -> None:
        object.__setattr__(self, "_cible", cible)
        object.__setattr__(self, "_noms", noms)
        object.__setattr__(self, "_module", module)
        object.__setattr__(self, "_cache", {})

    def __getattr__(self, nom: str) -> Any:
        valeur = getattr(self._cible, nom)
        if nom not in self._noms or not callable(valeur):
            return valeur
        cache: dict[str, Any] = self._cache
        if nom not in cache:
            cache[nom] = tracer(f"{self._module}.{nom}", module=self._module)(valeur)
        return cache[nom]

    def __setattr__(self, nom: str, valeur: Any) -> None:
        setattr(self._cible, nom, valeur)

    def __repr__(self) -> str:
        return f"<instrumenté {self._cible!r}>"


def instrumenter[T](objet: T, protocole: type[Any], *, module: str | None = None) -> T:
    """Rend ``objet`` vu à travers un mandataire qui trace chaque opération de ``protocole``.

    ``module`` vaut par défaut le nom du contrat en minuscules (``FournisseurModele`` donne
    ``fournisseurmodele``). Un puits d'événements ne s'instrumente pas : il s'émettrait
    lui-même à l'infini.
    """
    if protocole is PuitsEvenements:
        raise ValueError("Un puits d'événements ne peut pas être instrumenté.")
    contrat = getattr(protocole, "__contrat__", None)
    mod = module or (contrat.nom if contrat else protocole.__name__).lower()
    return cast(T, _Instrumente(objet, frozenset(operations(protocole)), mod))


def cible_instrumentee(objet: Any) -> Any:
    """L'objet réel derrière un mandataire d'instrumentation (ou l'objet lui-même)."""
    if isinstance(objet, _Instrumente):
        return object.__getattribute__(objet, "_cible")
    return objet
