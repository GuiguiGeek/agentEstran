"""Embedding local sur CPU par ONNX Runtime (étape 3.2, EF-RAG-05, ET-RAG-01, ET-RAG-02).

Modèle par défaut : *multilingual-e5-small* quantifié int8 (384 dimensions, 118 Mo, licence
MIT), bon en français et assez léger pour un Raspberry Pi. Ses fichiers sont téléchargés une
fois, à une révision figée, et vérifiés par SHA-256 avant usage : un fichier altéré est
refusé (même prudence que pour les dépendances Python).

- Les modèles e5 attendent un préfixe : ``passage: `` pour un document, ``query: `` pour une
  requête. :meth:`EmbedderONNX.vectoriser` le met selon ``requete``.
- Vecteur d'un texte : moyenne des états cachés pondérée par le masque d'attention, puis
  normalisation L2 (le produit scalaire devient le cosinus).
- Nombre de cœurs plafonné (``fils``, 2 par défaut) pour ne pas affamer les boucles des
  agents, en particulier sur un Raspberry Pi (ET-RAG-02).
- Textes triés par longueur avant les lots : moins de remplissage, donc plus rapide.
- Un seul exemplaire du modèle par processus (:func:`embedder_onnx_partage`, issue #121) ;
  l'API le libère après une période sans usage (``liberer_apres_s``). Sur un Raspberry Pi,
  l'arène mémoire d'ONNX Runtime est coupée : elle garde des tampons après chaque lot.

Sans ONNX Runtime (macOS Intel, pour lequel il n'existe plus de roue), :class:`EmbedderReseau`
délègue à un serveur d'embedding du réseau (Ollama, vLLM…) par LiteLLM.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Protocol, cast

import numpy as np

from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente, ErreurTemporaire
from estran.modules.rag.stockage import en_fil_rag

FILS_PAR_DEFAUT = 2
TAILLE_LOT = 16


@dataclass(frozen=True)
class FichierModele:
    chemin: str
    sha256: str
    taille: int


@dataclass(frozen=True)
class CatalogueModele:
    """Un modèle d'embedding téléchargeable, figé à une révision."""

    nom: str
    depot: str
    revision: str
    modele: FichierModele
    tokenizer: FichierModele
    dimension: int
    longueur_max: int = 512
    prefixe_passage: str = ""
    prefixe_requete: str = ""

    @property
    def identifiant(self) -> str:
        """Identifiant et version du modèle, stockés avec chaque index (ET-RAG-01)."""
        return f"{self.nom}@{self.revision[:12]}"

    def url(self, fichier: FichierModele) -> str:
        return f"https://huggingface.co/{self.depot}/resolve/{self.revision}/{fichier.chemin}"


E5_SMALL_INT8 = CatalogueModele(
    nom="multilingual-e5-small-int8",
    depot="Xenova/multilingual-e5-small",
    revision="761b726dd34fb83930e26aab4e9ac3899aa1fa78",
    modele=FichierModele(
        "onnx/model_quantized.onnx",
        "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
        118_308_185,
    ),
    tokenizer=FichierModele(
        "tokenizer.json",
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        17_082_730,
    ),
    dimension=384,
    prefixe_passage="passage: ",
    prefixe_requete="query: ",
)

CATALOGUE: dict[str, CatalogueModele] = {E5_SMALL_INT8.nom: E5_SMALL_INT8}


def _sha256(chemin: Path) -> str:
    empreinte = hashlib.sha256()
    with chemin.open("rb") as fichier:
        for bloc in iter(lambda: fichier.read(1 << 20), b""):
            empreinte.update(bloc)
    return empreinte.hexdigest()


def dossier_modele(racine: Path, catalogue: CatalogueModele = E5_SMALL_INT8) -> Path:
    """Emplacement des fichiers d'un modèle sous le dossier de données d'Estran."""
    return racine / "modeles" / "embedding" / catalogue.nom


def chemin_local(dossier: Path, fichier: FichierModele) -> Path:
    return dossier / Path(fichier.chemin).name


def modele_present(catalogue: CatalogueModele, dossier: Path) -> bool:
    """Fichiers présents à la bonne taille (le SHA-256 est vérifié au téléchargement)."""
    return all(
        (p := chemin_local(dossier, f)).is_file() and p.stat().st_size == f.taille
        for f in (catalogue.modele, catalogue.tokenizer)
    )


Ouvrir = Callable[[str], Any]


def telecharger_modele(
    catalogue: CatalogueModele,
    dossier: Path,
    ouvrir: Ouvrir | None = None,
    progression: Callable[[str, int, int], None] | None = None,
) -> Path:
    """Télécharge les fichiers manquants dans ``dossier`` et vérifie leur SHA-256.

    Écriture dans un fichier partiel puis renommage : un fichier présent est toujours complet.
    Une empreinte différente lève ``ErreurPermanente`` et le fichier est supprimé.
    """
    ouvrir = ouvrir or (lambda url: urllib.request.urlopen(url, timeout=60))
    dossier.mkdir(parents=True, exist_ok=True)
    for fichier in (catalogue.modele, catalogue.tokenizer):
        cible = chemin_local(dossier, fichier)
        if cible.is_file() and cible.stat().st_size == fichier.taille:
            continue
        partiel = cible.with_name(cible.name + ".partiel")
        empreinte = hashlib.sha256()
        recu = 0
        try:
            with ouvrir(catalogue.url(fichier)) as reponse, partiel.open("wb") as sortie:
                for bloc in iter(lambda: reponse.read(1 << 20), b""):
                    sortie.write(bloc)
                    empreinte.update(bloc)
                    recu += len(bloc)
                    if progression:
                        progression(fichier.chemin, recu, fichier.taille)
        except OSError as erreur:
            partiel.unlink(missing_ok=True)
            raise ErreurTemporaire(f"Téléchargement de {fichier.chemin} : {erreur}") from erreur
        if empreinte.hexdigest() != fichier.sha256:
            partiel.unlink(missing_ok=True)
            raise ErreurPermanente(
                f"Empreinte inattendue pour {fichier.chemin} : fichier refusé "
                f"({empreinte.hexdigest()} au lieu de {fichier.sha256})."
            )
        partiel.replace(cible)
    return dossier


class Encodage(Protocol):
    ids: list[int]
    attention_mask: list[int]


class Tokenizer(Protocol):
    def encode_batch(self, textes: list[str]) -> list[Encodage]: ...


class Session(Protocol):
    def get_inputs(self) -> list[Any]: ...

    def run(self, sorties: Any, entrees: dict[str, Any]) -> list[Any]: ...


def _session_onnx(chemin: Path, fils: int) -> Session:
    try:
        import onnxruntime as ort
    except ImportError as erreur:  # pragma: no cover - dépend de la plateforme
        raise ErreurConfiguration(
            "ONNX Runtime n'est pas disponible sur cette machine : configurez un serveur "
            "d'embedding du réseau (EmbedderReseau)."
        ) from erreur
    options = ort.SessionOptions()
    options.enable_cpu_mem_arena = not _sur_raspberry_pi()
    options.intra_op_num_threads = fils
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    session: Session = ort.InferenceSession(
        str(chemin), sess_options=options, providers=["CPUExecutionProvider"]
    )
    return session


def _sur_raspberry_pi() -> bool:
    from estran.modules.plateforme import detecter_systeme

    return detecter_systeme() == "raspberrypi"


def _tokenizer_hf(chemin: Path, longueur_max: int) -> Tokenizer:
    from tokenizers import Tokenizer as TokenizerHF

    tokenizer = TokenizerHF.from_file(str(chemin))
    tokenizer.enable_truncation(max_length=longueur_max)
    tokenizer.enable_padding()
    return cast(Tokenizer, tokenizer)


def regroupement_moyen(etats: np.ndarray, masque: np.ndarray) -> np.ndarray:
    """Moyenne des états cachés sur les tokens réels, puis normalisation L2."""
    poids = masque[..., None].astype(np.float32)
    somme = (etats * poids).sum(axis=1)
    moyenne = somme / np.clip(poids.sum(axis=1), 1e-9, None)
    normes = np.linalg.norm(moyenne, axis=1, keepdims=True)
    resultat: np.ndarray = moyenne / np.clip(normes, 1e-12, None)
    return resultat


@dataclass
class EmbedderONNX:
    """Implémentation par défaut du contrat ``Embedder`` : ONNX Runtime sur CPU."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Embedder": "0.2.0"}

    dossier: Path
    catalogue: CatalogueModele = E5_SMALL_INT8
    fils: int = FILS_PAR_DEFAUT
    taille_lot: int = TAILLE_LOT
    fabrique_session: Callable[[Path, int], Session] = _session_onnx
    fabrique_tokenizer: Callable[[Path, int], Tokenizer] = _tokenizer_hf
    _session: Session | None = field(default=None, init=False, repr=False)
    _tokenizer: Tokenizer | None = field(default=None, init=False, repr=False)
    _entrees: set[str] = field(default_factory=set, init=False, repr=False)
    #: Libère le modèle après autant de secondes sans usage (``None`` : jamais).
    liberer_apres_s: float | None = None
    _verrou: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _dernier_usage: float = field(default=0.0, init=False, repr=False)
    _minuterie: threading.Timer | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.dossier = Path(self.dossier)
        self.fils = max(1, min(self.fils, os.cpu_count() or 1))

    @property
    def charge(self) -> bool:
        return self._session is not None

    def decharger(self) -> None:
        """Libère la session et le tokenizer ; le prochain usage les recharge."""
        with self._verrou:
            self._session = None
            self._tokenizer = None
            self._entrees = set()
            if self._minuterie is not None:
                self._minuterie.cancel()
                self._minuterie = None

    def _programmer_liberation(self) -> None:
        if self.liberer_apres_s is None:
            return
        with self._verrou:
            self._dernier_usage = time.monotonic()
            if self._minuterie is None:
                self._armer(self.liberer_apres_s)

    def _armer(self, delai_s: float) -> None:
        minuterie = threading.Timer(delai_s, self._verifier_inactivite)
        minuterie.daemon = True
        self._minuterie = minuterie
        minuterie.start()

    def _verifier_inactivite(self) -> None:
        assert self.liberer_apres_s is not None
        with self._verrou:
            self._minuterie = None
            reste = self._dernier_usage + self.liberer_apres_s - time.monotonic()
            if reste > 0:
                self._armer(reste)
            else:
                self.decharger()

    @property
    def dimension(self) -> int:
        return self.catalogue.dimension

    @property
    def identifiant_modele(self) -> str:
        return self.catalogue.identifiant

    def charger(self) -> None:
        """Charge le modèle (une fois) ; les fichiers doivent avoir été téléchargés."""
        with self._verrou:
            self._charger()

    def _charger(self) -> None:
        if self._session is not None:
            return
        if not modele_present(self.catalogue, self.dossier):
            raise ErreurConfiguration(
                f"Modèle d'embedding absent de {self.dossier} : lancez "
                "« estran rag modele telecharger »."
            )
        self._tokenizer = self.fabrique_tokenizer(
            chemin_local(self.dossier, self.catalogue.tokenizer), self.catalogue.longueur_max
        )
        self._session = self.fabrique_session(
            chemin_local(self.dossier, self.catalogue.modele), self.fils
        )
        self._entrees = {e.name for e in self._session.get_inputs()}

    def vectoriser_sync(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        if not textes:
            return []
        with self._verrou:
            self._charger()
            try:
                return self._vectoriser(textes, requete)
            finally:
                self._programmer_liberation()

    def _vectoriser(self, textes: Sequence[str], requete: bool) -> list[list[float]]:
        assert self._session is not None and self._tokenizer is not None
        prefixe = self.catalogue.prefixe_requete if requete else self.catalogue.prefixe_passage
        ordre = sorted(range(len(textes)), key=lambda i: len(textes[i]))
        resultat: list[list[float]] = [[] for _ in textes]
        for debut in range(0, len(ordre), self.taille_lot):
            indices = ordre[debut : debut + self.taille_lot]
            encodages = self._tokenizer.encode_batch([prefixe + textes[i] for i in indices])
            ids = np.array([e.ids for e in encodages], dtype=np.int64)
            masque = np.array([e.attention_mask for e in encodages], dtype=np.int64)
            entrees = {"input_ids": ids, "attention_mask": masque}
            if "token_type_ids" in self._entrees:
                entrees["token_type_ids"] = np.zeros_like(ids)
            etats = np.asarray(self._session.run(None, entrees)[0])
            vecteurs = regroupement_moyen(etats, masque)
            for i, vecteur in zip(indices, vecteurs, strict=True):
                resultat[i] = vecteur.astype(np.float32).tolist()
        return resultat

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        return await en_fil_rag(self.vectoriser_sync, list(textes), requete)


_partages: dict[tuple[str, str], EmbedderONNX] = {}
_verrou_partages = threading.Lock()


def embedder_onnx_partage(
    dossier: Path,
    catalogue: CatalogueModele = E5_SMALL_INT8,
    *,
    liberer_apres_s: float | None = None,
) -> EmbedderONNX:
    """L'exemplaire du processus pour ce modèle (issue #121) : un seul modèle en mémoire,
    que l'ouvrent la boucle, la surveillance des sources, le forum ou l'API.

    ``liberer_apres_s`` ne s'applique qu'à la création (l'API le donne, pas les agents).
    """
    cle = (str(Path(dossier).resolve()), catalogue.identifiant)
    with _verrou_partages:
        embedder = _partages.get(cle)
        if embedder is None:
            embedder = EmbedderONNX(Path(dossier), catalogue, liberer_apres_s=liberer_apres_s)
            _partages[cle] = embedder
        return embedder


@dataclass
class EmbedderReseau:
    """Embedding par un serveur du réseau, via LiteLLM (``ollama/…``, ``openai/…``)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Embedder": "0.2.0"}

    modele: str
    dimension_attendue: int
    adresse: str | None = None
    prefixe_passage: str = ""
    prefixe_requete: str = ""
    taille_lot: int = 32

    @property
    def dimension(self) -> int:
        return self.dimension_attendue

    @property
    def identifiant_modele(self) -> str:
        return f"reseau:{self.modele}"

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        import litellm

        prefixe = self.prefixe_requete if requete else self.prefixe_passage
        resultat: list[list[float]] = []
        for debut in range(0, len(textes), self.taille_lot):
            lot = [prefixe + t for t in textes[debut : debut + self.taille_lot]]
            try:
                reponse = await litellm.aembedding(
                    model=self.modele, input=lot, api_base=self.adresse
                )
            except Exception as erreur:
                raise ErreurTemporaire(f"Serveur d'embedding : {erreur}") from erreur
            for element in reponse.data:
                vecteur = np.asarray(element["embedding"], dtype=np.float32)
                if vecteur.shape != (self.dimension_attendue,):
                    raise ErreurPermanente(
                        f"Dimension {vecteur.shape} reçue, {self.dimension_attendue} attendue."
                    )
                norme = float(np.linalg.norm(vecteur)) or 1.0
                resultat.append((vecteur / norme).tolist())
        return resultat
