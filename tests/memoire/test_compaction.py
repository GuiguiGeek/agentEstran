"""Compaction du contexte : micro, par modèle, troncature, archive et journal (ADR 0017)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from estran.core.compaction import (
    BALISE_COMPACTION,
    LOTS_MAX,
    RESUME_MAX_CARACTERES,
    ArchiveMemoire,
    CompacteurModele,
    Compaction,
    _fusionner_resumes,
    _sans_archive,
    debut_variable,
    estimer_messages,
    grouper,
    resume_conversationnel,
    tronquer,
)
from estran.core.config import ConfigCompaction
from estran.core.evenements import BusEvenements, definir_bus
from estran.core.memoire import OutilRappel
from estran.core.registre_modeles import Role
from estran.interfaces import Compacteur
from estran.interfaces.types import EtageMemoire, MessageModele, ResultatCompaction
from estran.modules.memoire import MemoireSQLite
from estran.modules.telemetrie import PuitsMemoire
from estran.persistance import DossierDonnees, initialiser

REGLES = {"projet": "Estran", "carte": "C1", "boucle": "B1"}


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def memoire(tmp_path: Path) -> Iterator[MemoireSQLite]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    m = MemoireSQLite(d.agent_db("principal"))
    yield m
    m.fermer()


@pytest.fixture
def puits() -> Iterator[PuitsMemoire]:
    p = PuitsMemoire()
    bus = BusEvenements()
    bus.brancher(p)
    ancien = definir_bus(bus)
    yield p
    definir_bus(ancien)


def msg(role: str, contenu: str, **champs: Any) -> MessageModele:
    return MessageModele(role=role, contenu=contenu, **champs)


def contexte(tours: int, taille: int = 3000) -> list[MessageModele]:
    """Préfixe (consignes, projet, carte) puis ``tours`` tours avec un résultat d'outil."""
    messages = [
        msg("system", "Consignes stables."),
        msg("user", "<projet>\nDécisions.\n</projet>"),
        msg("user", "<carte>\nTitre : Écrire le rapport\n</carte>"),
    ]
    for i in range(tours):
        messages.append(
            msg(
                "assistant",
                f"Raisonnement {i}",
                appels_outils=[{"id": f"a{i}", "nom": "lire", "arguments": {"n": i}}],
            )
        )
        messages.append(msg("tool", f"résultat {i} " + "x" * taille, id_appel=f"a{i}"))
    return messages


@dataclass
class Reponse:
    contenu: str


@dataclass
class Resultat:
    reponse: Reponse
    modele: str = "compacteur-local"


@dataclass
class FauxGenerateur:
    reponse: str | Exception
    recus: list[tuple[Role, list[MessageModele]]] = field(default_factory=list)

    async def generer_pour_role(self, role: Role, messages: Any, **_: Any) -> Resultat:
        self.recus.append((role, list(messages)))
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return Resultat(Reponse(self.reponse))


# --- Découpage ------------------------------------------------------------------------------


def test_prefixe_et_elements_indivisibles() -> None:
    messages = contexte(2)
    assert debut_variable(messages) == 3
    groupes = grouper(messages[3:])
    assert [[m.role for m in g] for g in groupes] == [["assistant", "tool"]] * 2
    assert debut_variable([msg("system", "s"), msg("user", "<projet>p</projet>")]) == 2
    assert estimer_messages(messages) > 2000


# --- Micro-compaction -----------------------------------------------------------------------


def test_ef_cmp_03_micro_compaction(memoire: MemoireSQLite) -> None:
    compacteur = CompacteurModele(FauxGenerateur("{}"), ArchiveMemoire(memoire))
    assert isinstance(compacteur, Compacteur)
    messages = contexte(5)
    r = run(
        compacteur.micro_compacter(
            messages, {**REGLES, "age_micro_tours": 3, "taille_micro_tokens": 400}
        )
    )
    assert r.messages[:3] == messages[:3]  # EF-CMP-07 : préfixe intact
    outils = [m for m in r.messages if m.role == "tool"]
    assert [str(m.contenu).startswith("[résultat archivé") for m in outils] == [
        True,
        True,
        False,
        False,
        False,
    ]
    assert len(r.archives) == 2 and r.retires == 2
    # EF-CMP-08 : l'original est à l'étage archive, et le rappel le retrouve.
    s = run(memoire.lire(r.archives[0]))
    assert s is not None and s.etage is EtageMemoire.ARCHIVE and "x" * 3000 in s.contenu
    assert f"archive:{s.id}" in str(outils[0].contenu)
    texte = run(
        OutilRappel(memoire).executer({"identifiant": f"archive:{s.id}"}, {"projet": "Estran"})
    )
    assert "résultat 0" in texte
    # Rejouer ne réarchive rien.
    assert (
        run(compacteur.micro_compacter(r.messages, {**REGLES, "age_micro_tours": 3})).retires == 0
    )


# --- Compaction par modèle ------------------------------------------------------------------


def test_ef_cmp_04_a_06_compaction_par_modele(memoire: MemoireSQLite) -> None:
    """EF-CMP-04, EF-CMP-05 (à conserver), EF-CMP-06 (à retirer) : compaction par modèle."""
    reponse = json.dumps(
        {
            "resume": "Fichiers 0 et 1 lus ; il reste la conclusion.",
            "elements": [
                {"numero": 1, "decision": "retirer"},
                {"numero": 2, "decision": "resumer", "resume": "Le fichier 1 compte 42 lignes."},
                {"numero": 3, "decision": "retirer"},
            ],
        }
    )
    generateur = FauxGenerateur(reponse)
    compacteur = CompacteurModele(generateur, ArchiveMemoire(memoire))
    messages = contexte(5, taille=100)
    regles = {**REGLES, "tours_recents": 2, "thinkings_conserves": 3}
    r = run(compacteur.compacter(messages, regles))

    role, envoyes = generateur.recus[0]
    assert role is Role.COMPACTION
    consignes = str(envoyes[0].contenu)
    for a_garder in ("plan en cours", "décisions", "résultats d'outils encore utiles",
                     "erreurs non résolues"):  # fmt: skip
        assert a_garder in consignes  # EF-CMP-05
    for a_retirer in ("se redéduit", "pistes abandonnées", "obsolètes", "répétitions"):
        assert a_retirer in consignes  # EF-CMP-06
    assert "Écrire le rapport" in str(envoyes[1].contenu)  # la consigne de la carte
    assert "Consignes stables." not in str(envoyes[1].contenu)  # jamais le préfixe
    assert 'numero="4"' not in str(envoyes[1].contenu)  # 2 derniers tours protégés
    assert r.messages[:3] == messages[:3]
    resume = r.messages[3]
    assert str(resume.contenu).startswith(BALISE_COMPACTION)
    assert "42 lignes" in str(resume.contenu) and "il reste la conclusion" in str(resume.contenu)
    # Élément 3 = 3e raisonnement en partant de la fin : gardé (N = 3 derniers thinkings).
    restants = [m.contenu for m in r.messages if m.role == "assistant"]
    assert restants == ["Raisonnement 2", "Raisonnement 3", "Raisonnement 4"]
    assert r.retires == 2 and len(r.archives) == 2 and r.modele == "compacteur-local"
    # Un appel n'est jamais séparé de son résultat.
    ids = {m.id_appel for m in r.messages if m.role == "tool"}
    assert ids == {a["id"] for m in r.messages for a in m.appels_outils}

    # Une deuxième compaction fusionne les résumés en un seul message.
    generateur.reponse = json.dumps(
        {"resume": "Conclusion entamée.", "elements": [{"numero": 1, "decision": "retirer"}]}
    )
    r2 = run(compacteur.compacter([*r.messages, *contexte(3, 10)[3:]], regles))
    resumes = [m for m in r2.messages if str(m.contenu).startswith(BALISE_COMPACTION)]
    assert len(resumes) == 1 and "42 lignes" in str(resumes[0].contenu)


def test_reponse_illisible_du_compacteur(memoire: MemoireSQLite) -> None:
    compacteur = CompacteurModele(FauxGenerateur("pas de JSON"), ArchiveMemoire(memoire))
    with pytest.raises(Exception, match="illisible"):
        run(compacteur.compacter(contexte(5), REGLES))


# --- Troncature et orchestration ------------------------------------------------------------


def test_ef_cmp_10_troncature_deterministe(memoire: MemoireSQLite) -> None:
    async def compter(ms: Sequence[MessageModele]) -> int:
        return estimer_messages(ms)

    messages = contexte(6, taille=600)
    r = run(tronquer(messages, 800, compter, ArchiveMemoire(memoire), REGLES))
    assert r.messages[:3] == messages[:3]
    assert str(r.messages[3].contenu).startswith(BALISE_COMPACTION)
    assert r.messages[-1] == messages[-1]  # le dernier tour reste toujours
    assert r.retires >= 3 and len(r.archives) == 1
    assert estimer_messages(r.messages) <= 800
    assert run(tronquer(r.messages, 10_000, compter, ArchiveMemoire(memoire), REGLES)).retires == 0


class CompacteurScripte:
    def __init__(self, micro: ResultatCompaction | Exception, modele: Any) -> None:
        self.micro, self.modele = micro, modele
        self.appels: list[str] = []

    async def micro_compacter(self, contexte: Any, regles: Any) -> ResultatCompaction:
        self.appels.append("micro")
        if isinstance(self.micro, Exception):
            raise self.micro
        return self.micro

    async def compacter(self, contexte: Any, regles: Any) -> ResultatCompaction:
        self.appels.append("modele")
        if isinstance(self.modele, Exception):
            raise self.modele
        return self.modele


def test_ef_cmp_02_seuil_en_pourcentage_de_la_fenetre(memoire: MemoireSQLite) -> None:
    async def compteur(ms: Sequence[MessageModele], ctx: dict[str, Any]) -> tuple[int, int]:
        assert ctx["niveau"] == "standard"
        return 6_100, 10_000

    scripte = CompacteurScripte(ResultatCompaction(messages=contexte(1, 10)), None)
    c = Compaction(
        scripte, ArchiveMemoire(memoire), ConfigCompaction(seuil_pourcentage=60), compteur=compteur
    )
    # 6 100 > 60 % de 10 000 : compaction, mais le compteur mesure toujours 6 100…
    resultat = run(c.reduire(contexte(4), {**REGLES, "niveau": "standard"}))
    # … donc micro, puis modèle (qui renvoie None : échec), puis troncature.
    assert scripte.appels == ["micro", "modele"]
    assert resultat[:3] == contexte(1)[:3]

    seuil_fixe = Compaction(
        scripte, ArchiveMemoire(memoire), ConfigCompaction(seuil_tokens=7_000), compteur=compteur
    )
    messages = contexte(4)
    assert run(seuil_fixe.reduire(messages, {**REGLES, "niveau": "standard"})) == messages


def test_ef_cmp_09_journal_et_arret_des_que_sous_le_seuil(
    memoire: MemoireSQLite, puits: PuitsMemoire
) -> None:
    petit = contexte(1, 10)
    scripte = CompacteurScripte(
        ResultatCompaction(messages=petit, retires=3, archives=["A"]),
        AssertionError("le modèle ne doit pas être appelé"),
    )
    c = Compaction(scripte, ArchiveMemoire(memoire), ConfigCompaction(seuil_tokens=1_000))
    assert run(c.reduire(contexte(5), REGLES)) == petit
    assert scripte.appels == ["micro"]
    (journal,) = [e for e in puits.evenements if e.nom == "compaction.journal"]
    a = journal.attributs
    assert a["tokens_avant"] > 1_000 >= a["tokens_apres"]
    assert (a["etapes"], a["retires"], a["archives"]) == (["micro"], 3, ["A"])


def test_echecs_en_cascade_puis_troncature(memoire: MemoireSQLite, puits: PuitsMemoire) -> None:
    scripte = CompacteurScripte(RuntimeError("micro"), RuntimeError("modèle"))
    c = Compaction(scripte, ArchiveMemoire(memoire), ConfigCompaction(seuil_tokens=1_000))
    resultat = run(c.reduire(contexte(6, taille=600), REGLES))
    assert estimer_messages(resultat) <= 1_000 or len(grouper(resultat[3:])) <= 2
    assert sum(e.nom == "compaction.echec" for e in puits.evenements) == 2
    (journal,) = [e for e in puits.evenements if e.nom == "compaction.journal"]
    assert journal.attributs["etapes"] == ["troncature"]


def test_sans_compacteur_ni_archive(puits: PuitsMemoire) -> None:
    async def archive_cassee(texte: str, regles: dict[str, Any]) -> str | None:
        raise RuntimeError("disque plein")

    c = Compaction(None, archive_cassee, ConfigCompaction(seuil_tokens=1_000))
    resultat = run(c.reduire(contexte(6, taille=600), REGLES))
    assert len(resultat) < len(contexte(6))
    assert any(e.nom == "compaction.archive" for e in puits.evenements)


def test_compaction_protege_thinkings_sans_bloquer_outils_volumineux(
    memoire: MemoireSQLite,
) -> None:
    """Moins de 10 tours avec thinkings_conserves=10 : les outils volumineux sont compactés
    sans toucher aux raisonnements assistant ni envoyer de groupes totalement protégés."""
    reponse = json.dumps(
        {
            "resume": "Premiers résultats archivés.",
            "elements": [
                {"numero": 1, "decision": "retirer"},
                {"numero": 2, "decision": "resumer", "resume": "Résumé outil 1."},
            ],
        }
    )
    generateur = FauxGenerateur(reponse)
    compacteur = CompacteurModele(generateur, ArchiveMemoire(memoire))
    # 4 tours < thinkings_conserves=10, avec gros résultats d'outils (600 caractères).
    messages = contexte(4, taille=600)
    regles = {**REGLES, "tours_recents": 2, "thinkings_conserves": 10}
    r = run(compacteur.compacter(messages, regles))
    # Les 4 raisonnements assistant restent, mais les 2 premiers résultats d'outils sont archivés.
    assert [m.contenu for m in r.messages if m.role == "assistant"] == [
        f"Raisonnement {i}" for i in range(4)
    ]
    outils = [str(m.contenu) for m in r.messages if m.role == "tool"]
    assert outils[0].startswith("[résultat archivé")
    assert outils[1].startswith("[résultat archivé") and "Résumé outil 1." in outils[1]
    assert not outils[2].startswith("[résultat archivé")
    assert r.retires == 2 and len(r.archives) == 2
    assert estimer_messages(r.messages) < estimer_messages(messages)
    # Une seconde passe n'envoie plus les groupes déjà archivés et protégés au modèle.
    r2 = run(compacteur.compacter(r.messages, regles))
    assert len(generateur.recus) == 1 and r2.messages == r.messages


def test_fusionner_resumes_reste_borne() -> None:
    corps = "ancien résumé détaillé\n" * 300
    ancien = [msg("user", f"{BALISE_COMPACTION}\n{corps}</compaction>")]
    fusionne = _fusionner_resumes([ancien], "Dernier point important.", ["[archive:A1]"])
    contenu = str(fusionne.contenu)
    assert "Dernier point important." in contenu
    assert len(contenu) <= RESUME_MAX_CARACTERES + 300


def test_tronquer_dichotomique_reduit_les_appels_compter(memoire: MemoireSQLite) -> None:
    appels = 0

    async def compter(ms: Sequence[MessageModele]) -> int:
        nonlocal appels
        appels += 1
        return estimer_messages(ms)

    messages = contexte(30, taille=300)
    r = run(tronquer(messages, 1_500, compter, ArchiveMemoire(memoire), REGLES))
    assert estimer_messages(r.messages) <= 1_500
    assert r.retires > 0
    assert appels <= 7  # O(log2(30)) au lieu de ~30 appels linéaires


# --- Hystérésis, doubles lectures, forme du résumé, requête bornée (ADR 0086) ------------------


def test_hysteresis_compacte_jusqu_a_la_cible_puis_laisse_l_historique(
    memoire: MemoireSQLite, puits: PuitsMemoire
) -> None:
    """60 % franchi : descente sous 45 %, puis plus rien ne bouge tant que 60 % tient."""
    fenetre = 10_000

    async def compteur(ms: Sequence[MessageModele], ctx: dict[str, Any]) -> tuple[int, int]:
        return estimer_messages(ms), fenetre

    c = Compaction(None, ArchiveMemoire(memoire), ConfigCompaction(), compteur=compteur)
    messages = contexte(12, taille=1_300)  # ~5 500 tokens
    assert 4_500 < estimer_messages(messages) <= 6_000
    assert run(c.reduire(messages, REGLES)) == messages  # sous le seuil : intact

    messages += contexte(1, taille=1_300)[3:]  # franchit 60 %
    reduit = run(c.reduire(messages, REGLES))
    assert estimer_messages(reduit) <= 4_500  # cible 45 %, pas juste sous 60 %
    (journal,) = [e for e in puits.evenements if e.nom == "compaction.journal"]
    assert (journal.attributs["seuil"], journal.attributs["cible"]) == (6_000, 4_500)

    # Les tours suivants s'ajoutent sans retoucher l'historique compacté.
    suite = list(reduit)
    for _ in range(2):
        suite += contexte(1, taille=1_300)[3:]
        assert run(c.reduire(suite, REGLES)) == suite


def test_cible_ramenee_au_seuil_et_proportionnelle_au_seuil_fixe() -> None:
    async def compteur(ms: Sequence[MessageModele], ctx: dict[str, Any]) -> tuple[int, int]:
        return 0, 10_000

    async def mesurer(config: ConfigCompaction) -> tuple[int, int]:
        m = await Compaction(None, _sans_archive, config, compteur=compteur)._mesurer([], {})
        return m.seuil, m.cible

    assert run(mesurer(ConfigCompaction(seuil_pourcentage=40))) == (4_000, 4_000)
    assert run(mesurer(ConfigCompaction(seuil_tokens=8_000))) == (8_000, 6_000)


def _lecture(ident: str, chemin: str, contenu: str, **args: Any) -> list[MessageModele]:
    return [
        msg(
            "assistant",
            f"Je lis {chemin}",
            appels_outils=[
                {"id": ident, "nom": "lire_fichier", "arguments": {"chemin": chemin, **args}}
            ],
        ),
        msg("tool", contenu, id_appel=ident),
    ]


def test_micro_elide_les_lectures_refaites_a_l_identique(memoire: MemoireSQLite) -> None:
    generateur = FauxGenerateur(AssertionError("aucun modèle"))
    compacteur = CompacteurModele(generateur, ArchiveMemoire(memoire))
    messages = [
        *contexte(0),
        *_lecture("l1", "src/a.py", "version 1 du fichier a"),
        *_lecture("l2", "src/b.py", "fichier b"),
        *_lecture("l3", "src/a.py", "lignes 401 et plus", premiere_ligne=401),
        # Arguments en chaîne JSON (llama.cpp) : même lecture que l1.
        msg(
            "assistant",
            "Je relis a",
            appels_outils=[
                {"id": "l4", "nom": "lire_fichier", "arguments": '{"chemin": "src/a.py"}'}
            ],
        ),
        msg("tool", "version 2 du fichier a", id_appel="l4"),
    ]
    r = run(compacteur.micro_compacter(messages, {**REGLES, "age_micro_tours": 99}))
    sorties = {m.id_appel: str(m.contenu) for m in r.messages if m.role == "tool"}
    assert sorties["l1"].startswith("[lecture remplacée par une relecture plus récente de src/a.py")
    assert "[archive:" in sorties["l1"]
    assert sorties["l2"] == "fichier b"
    assert sorties["l3"] == "lignes 401 et plus"  # autre plage : gardée
    assert sorties["l4"] == "version 2 du fichier a"
    assert r.retires == 1 and len(r.archives) == 1
    assert "version 1" in run(memoire.lire(r.archives[0])).contenu
    assert generateur.recus == []
    # Déjà élidée : une deuxième passe ne change plus rien (historique stable).
    assert run(compacteur.micro_compacter(r.messages, REGLES)).retires == 0


@pytest.mark.parametrize(
    "texte",
    [
        "Bien sûr, voici le résumé de ce que nous avons fait.",
        "D'accord ! J'ai lu les fichiers.",
        "Here is the summary of the work.",
        "Le rapport est écrit. Veux-tu que je l'envoie ?",
        "Rapport rédigé, reste la relecture. N'hésite pas à demander.",
    ],
)
def test_resume_conversationnel_detecte(texte: str) -> None:
    assert resume_conversationnel(texte)


def test_memo_factuel_accepte() -> None:
    assert not resume_conversationnel("")
    assert not resume_conversationnel("Lu src/a.py (42 lignes). Reste : écrire les tests.")
    assert not resume_conversationnel("Voie rapide abandonnée ; décision : SQLite.")


def _decisions(resume: str, element: str = "Lu 42 lignes.") -> str:
    return json.dumps(
        {
            "resume": resume,
            "elements": [{"numero": 1, "decision": "resumer", "resume": element}],
        }
    )


@dataclass
class GenerateurSequence:
    reponses: list[str]
    recus: list[list[MessageModele]] = field(default_factory=list)

    async def generer_pour_role(self, role: Role, messages: Any, **_: Any) -> Resultat:
        self.recus.append(list(messages))
        return Resultat(Reponse(self.reponses[min(len(self.recus), len(self.reponses)) - 1]))


def test_resume_en_dialogue_redemande_une_fois(memoire: MemoireSQLite) -> None:
    generateur = GenerateurSequence(
        [_decisions("Bien sûr ! Voici où nous en sommes."), _decisions("Plan établi.")]
    )
    r = run(CompacteurModele(generateur, ArchiveMemoire(memoire)).compacter(contexte(5), REGLES))
    assert len(generateur.recus) == 2
    relance = generateur.recus[1]
    assert relance[-2].role == "assistant" and "réplique de chat" in str(relance[-1].contenu)
    resume = next(m for m in r.messages if str(m.contenu).startswith(BALISE_COMPACTION))
    assert "Plan établi." in str(resume.contenu) and "Bien sûr" not in str(resume.contenu)


def test_resume_en_dialogue_deux_fois_est_ecarte(
    memoire: MemoireSQLite, puits: PuitsMemoire
) -> None:
    generateur = GenerateurSequence(
        [_decisions("Voici le résumé !", "Bien sûr, j'ai lu le fichier, tu veux la suite ?")]
    )
    r = run(CompacteurModele(generateur, ArchiveMemoire(memoire)).compacter(contexte(5), REGLES))
    assert len(generateur.recus) == 2
    resume = next(m for m in r.messages if str(m.contenu).startswith(BALISE_COMPACTION))
    assert "Voici" not in str(resume.contenu) and "Bien sûr" not in str(resume.contenu)
    assert r.retires == 1 and "[archive:" in str(resume.contenu)  # retiré mais retrouvable
    assert any(e.nom == "compaction.resume_rejete" for e in puits.evenements)


def test_reponse_illisible_redemandee_une_fois(memoire: MemoireSQLite) -> None:
    generateur = GenerateurSequence(["pas de JSON", _decisions("Plan établi.")])
    r = run(CompacteurModele(generateur, ArchiveMemoire(memoire)).compacter(contexte(5), REGLES))
    assert len(generateur.recus) == 2 and r.retires == 1


def test_requete_bornee_et_decoupee_selon_la_fenetre_du_compacteur(
    memoire: MemoireSQLite,
) -> None:
    """Issue #120 : messages tronqués, lots à la taille de la fenêtre du modèle de compaction."""
    generateur = FauxGenerateur(json.dumps({"resume": "", "elements": []}))
    compacteur = CompacteurModele(generateur, ArchiveMemoire(memoire), fenetre=lambda: 6_000)
    messages = contexte(12, taille=20_000)
    run(compacteur.compacter(messages, {**REGLES, "element_max_caracteres": 1_500}))
    assert 2 <= len(generateur.recus) <= LOTS_MAX
    vus = 0
    for _, envoyes in generateur.recus:
        demande = str(envoyes[-1].contenu)
        assert estimer_messages(envoyes) <= 6_000
        assert "caractères omis" in demande
        vus += demande.count("<element numero=")
    assert vus == 10  # 12 tours moins les 2 récents protégés
    # Fenêtre large : un seul appel.
    large = FauxGenerateur(json.dumps({"resume": "", "elements": []}))
    run(
        CompacteurModele(large, ArchiveMemoire(memoire), fenetre=lambda: 200_000).compacter(
            messages, REGLES
        )
    )
    assert len(large.recus) == 1


def test_decisions_par_lot_renumerotees(memoire: MemoireSQLite) -> None:
    """Chaque lot numérote à partir de 1 ; la décision s'applique au bon élément."""
    retirer_premier = json.dumps(
        {"resume": "Lot traité.", "elements": [{"numero": 1, "decision": "retirer"}]}
    )
    generateur = FauxGenerateur(retirer_premier)
    compacteur = CompacteurModele(generateur, ArchiveMemoire(memoire), fenetre=lambda: 6_000)
    messages = contexte(12, taille=20_000)
    r = run(compacteur.compacter(messages, REGLES))
    lots = len(generateur.recus)
    assert lots >= 2 and r.retires == lots
    assert sum("Raisonnement 0" in str(m.contenu) for m in r.messages) == 0
