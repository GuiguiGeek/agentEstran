"""Canaux : Telegram (API simulée), e-mail (analyse des messages), secours (EF-HUM-06, 10)."""

import asyncio
import json
from collections.abc import Coroutine
from email.message import EmailMessage
from typing import Any

import httpx
import pytest

from estran.core.config import ConfigCanaux
from estran.interfaces import Canal
from estran.interfaces.erreurs import ErreurConfiguration, ErreurTemporaire
from estran.interfaces.types import DemandeApprobation, MessageEntrant, ReponseApprobation
from estran.modules.canaux import CanalEmail, CanalSecours, CanalTelegram, assembler_canal
from estran.modules.canaux.email import authentifie, lire_reponse
from estran.modules.canaux.telegram import decouper

ID = "01M9BSP5NF439H8TS6JEZKC7F4"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def demande() -> DemandeApprobation:
    return DemandeApprobation(id=ID, agent="principal", carte="c", titre_carte="Rapport",
                              boucle="b", cle="k", outil="publier")  # fmt: skip


class FauxTelegram:
    """API Bot simulée : enregistre les appels et sert des mises à jour."""

    def __init__(self, mises_a_jour: list[dict[str, Any]] | None = None, statut: int = 200):
        self.appels: list[tuple[str, dict[str, Any]]] = []
        self.mises_a_jour = mises_a_jour or []
        self.statut = statut

    def __call__(self, requete: httpx.Request) -> httpx.Response:
        methode = requete.url.path.rsplit("/", 1)[-1]
        corps = json.loads(requete.content or b"{}")
        self.appels.append((methode, corps))
        if self.statut != 200:
            return httpx.Response(self.statut, json={"ok": False, "description": "non"})
        if methode == "getUpdates":
            resultat, self.mises_a_jour = self.mises_a_jour, []
            return httpx.Response(200, json={"ok": True, "result": resultat})
        return httpx.Response(200, json={"ok": True, "result": {}})


def telegram(faux: FauxTelegram, autorises: list[int] | None = None) -> CanalTelegram:
    client = httpx.AsyncClient(transport=httpx.MockTransport(faux))
    return CanalTelegram("123:SECRET", autorises or [42], client=client, attente_releve_s=0)


def test_contrat_canal() -> None:
    assert isinstance(telegram(FauxTelegram()), Canal)
    courriel = CanalEmail(adresse="estran@ex.fr", mot_de_passe="x",
                          adresses_autorisees=["moi@ex.fr"], smtp_hote="smtp.ex.fr")  # fmt: skip
    assert isinstance(courriel, Canal)
    assert isinstance(CanalSecours([courriel]), Canal)


def test_configuration_incomplete_refusee() -> None:
    with pytest.raises(ErreurConfiguration):
        CanalTelegram("", [42])
    with pytest.raises(ErreurConfiguration):
        CanalTelegram("jeton", [])
    with pytest.raises(ErreurConfiguration):
        CanalEmail(adresse="a@b.c", mot_de_passe="", adresses_autorisees=[], smtp_hote="h")


def test_hum_06_envoi_et_demande_avec_boutons() -> None:
    faux = FauxTelegram()
    canal = telegram(faux, [42, 7])
    run(canal.envoyer("x" * 5000))
    run(canal.demander_approbation(demande()))
    envois = [c for m, c in faux.appels if m == "sendMessage"]
    assert [c["chat_id"] for c in envois] == [7, 7, 42, 42, 7, 42]  # 5000 car. = 2 messages
    boutons = envois[-1]["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in boutons] == ["Approuver", "Refuser", "Modifier"]
    assert [b["callback_data"] for b in boutons] == [f"ap:{ID}:a", f"ap:{ID}:r", f"ap:{ID}:m"]
    assert all(len(b["callback_data"].encode()) <= 64 for b in boutons)
    assert "publier" in envois[-1]["text"]


def test_hum_10_seuls_les_utilisateurs_autorises_sont_ecoutes() -> None:
    faux = FauxTelegram([
        {"update_id": 1, "message": {"message_id": 5, "from": {"id": 666}, "text": "/arret"}},
        {"update_id": 2, "message": {"message_id": 6, "from": {"id": 42}, "text": "/statut"}},
        {"update_id": 3, "callback_query": {"id": "q", "from": {"id": 42},
                                            "data": f"ap:{ID}:r", "message": {"message_id": 9}}},
        {"update_id": 4, "callback_query": {"id": "q2", "from": {"id": 666},
                                            "data": f"ap:{ID}:a"}},
    ])  # fmt: skip
    canal = telegram(faux)

    async def lire(n: int) -> list[MessageEntrant]:
        flux = canal.recevoir()
        return [await anext(flux) for _ in range(n)]

    messages = run(lire(2))
    assert messages[0].texte == "/statut" and messages[0].auteur == "42"
    assert messages[1].demande == ID and messages[1].reponse is ReponseApprobation.REFUSEE
    assert ("answerCallbackQuery", {"callback_query_id": "q"}) in faux.appels
    assert ("answerCallbackQuery", {"callback_query_id": "q2"}) not in faux.appels


def test_jeton_refuse_et_jeton_jamais_dans_les_erreurs() -> None:
    with pytest.raises(ErreurConfiguration):
        run(telegram(FauxTelegram(statut=401)).envoyer("x"))

    def panne(requete: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"échec vers {requete.url}")

    canal = CanalTelegram(
        "123:SECRET", [42], client=httpx.AsyncClient(transport=httpx.MockTransport(panne))
    )
    with pytest.raises(ErreurTemporaire) as erreur:
        run(canal.envoyer("x"))
    assert "SECRET" not in str(erreur.value)


def test_decouper() -> None:
    assert decouper("court") == ["court"]
    morceaux = decouper("a\n" * 3000, 100)
    assert all(len(m) <= 100 for m in morceaux) and "".join(morceaux).count("a") == 3000


# --- E-mail -----------------------------------------------------------------------------


def test_sec_08_authentification_dkim_ou_spf_du_domaine() -> None:
    ok = ["mx.ex.fr; dkim=pass header.d=perso.fr header.s=s1; spf=fail"]
    assert authentifie(ok, "perso.fr")
    assert authentifie(["mx; spf=pass smtp.mailfrom=moi@perso.fr"], "perso.fr")
    assert not authentifie(["mx; dkim=pass header.d=autre.fr"], "perso.fr")
    assert not authentifie(["mx; dkim=pass header.d=perso.fr.pirate.com"], "perso.fr")
    assert not authentifie(["mx; dkim=fail header.d=perso.fr"], "perso.fr")
    assert not authentifie([], "perso.fr")


def test_lire_reponse() -> None:
    assert lire_reponse("Approuver\n\n> ancien message") == (ReponseApprobation.APPROUVEE, "")
    assert lire_reponse("REFUSER pas ce mois-ci") == (ReponseApprobation.REFUSEE, "pas ce mois-ci")
    assert lire_reponse("modifier\nPublie la page contact") == (
        ReponseApprobation.MODIFIEE, "Publie la page contact",
    )  # fmt: skip
    assert lire_reponse("Bonjour") == (None, "")


def courriel(expediteur: str, objet: str, corps: str, resultats: str | None) -> EmailMessage:
    m = EmailMessage()
    m["From"] = expediteur
    m["Subject"] = objet
    if resultats:
        m["Authentication-Results"] = resultats
    m.set_content(corps)
    return m


def test_hum_10_email_liste_blanche_et_signature() -> None:
    canal = CanalEmail(adresse="estran@ex.fr", mot_de_passe="x",
                       adresses_autorisees=["Moi@Perso.fr"], smtp_hote="smtp.ex.fr")  # fmt: skip
    signe = "mx; dkim=pass header.d=perso.fr"
    reponse = canal._lire(courriel("Moi <moi@perso.fr>", f"Re: [Estran] Approbation {ID}",
                                   "refuser\ntrop cher", signe))  # fmt: skip
    assert reponse is not None and reponse.demande == ID
    assert reponse.reponse is ReponseApprobation.REFUSEE and reponse.texte == "trop cher"
    commande = canal._lire(courriel("moi@perso.fr", "Estran", "/statut\nmerci", signe))
    assert commande is not None and commande.texte == "/statut"
    assert canal._lire(courriel("moi@perso.fr", "x", "/arret", None)) is None  # non signé
    assert (
        canal._lire(courriel("pirate@x.fr", "x", "/arret", "mx; dkim=pass header.d=x.fr")) is None
    )


# --- Secours ----------------------------------------------------------------------------


class FauxCanal:
    def __init__(self, nom: str, panne: bool) -> None:
        self.nom = nom
        self.panne = panne
        self.envoyes: list[str] = []

    async def envoyer(self, texte: str) -> None:
        if self.panne:
            raise ErreurTemporaire("hors ligne")
        self.envoyes.append(texte)

    async def demander_approbation(self, demande: DemandeApprobation) -> None:
        await self.envoyer(demande.id)

    async def recevoir(self) -> Any:
        yield MessageEntrant(canal=self.nom, auteur="1", texte=f"de {self.nom}")
        await asyncio.Event().wait()


def test_hum_06_email_en_secours_de_telegram() -> None:
    principal, secours = FauxCanal("telegram", panne=True), FauxCanal("email", panne=False)
    canal = CanalSecours([principal, secours])
    assert canal.nom == "telegram+email"
    run(canal.envoyer("alerte"))
    run(canal.demander_approbation(demande()))
    assert secours.envoyes == ["alerte", ID]
    with pytest.raises(ErreurTemporaire):
        run(CanalSecours([FauxCanal("a", True)]).envoyer("x"))

    async def deux() -> set[str]:
        flux = canal.recevoir()
        recus = {(await anext(flux)).texte for _ in range(2)}
        await flux.aclose()
        return recus

    assert run(deux()) == {"de telegram", "de email"}


def test_assemblage_depuis_la_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    config = ConfigCanaux.model_validate({
        "telegram": {"actif": True, "utilisateurs_autorises": [42]},
        "email": {"actif": True, "adresse": "e@ex.fr", "smtp_hote": "smtp.ex.fr",
                  "adresses_autorisees": ["moi@ex.fr"]},
    })  # fmt: skip
    monkeypatch.delenv("TELEGRAM_JETON", raising=False)
    assert [c.nom for c in assembler_canal(config)] == ["email"]  # jeton absent : écarté
    monkeypatch.setenv("TELEGRAM_JETON", "123:abc")
    assert [c.nom for c in assembler_canal(config)] == ["telegram", "email"]
    assert assembler_canal(ConfigCanaux()) == []


def test_canal_secours_reprend_apres_erreur_temporaire() -> None:
    class CanalInstable(FauxCanal):
        def __init__(self) -> None:
            super().__init__("instable", panne=False)
            self.tentatives = 0

        async def recevoir(self) -> Any:
            self.tentatives += 1
            if self.tentatives == 1:
                raise ErreurTemporaire("coupure réseau")
            yield MessageEntrant(canal=self.nom, auteur="1", texte="repris")
            await asyncio.Event().wait()

    instable = CanalInstable()
    canal = CanalSecours([instable], delai_reconnexion_s=0.01, delai_reconnexion_max_s=0.05)

    async def lire_un() -> MessageEntrant:
        flux = canal.recevoir()
        try:
            return await asyncio.wait_for(anext(flux), 2)
        finally:
            await flux.aclose()

    msg = run(lire_un())
    assert msg.texte == "repris" and instable.tentatives >= 2


def test_email_peek_seen_et_premier_entete_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    import imaplib

    canal = CanalEmail(
        adresse="estran@ex.fr",
        mot_de_passe="x",
        adresses_autorisees=["moi@perso.fr"],
        smtp_hote="smtp.ex.fr",
        imap_hote="imap.ex.fr",
    )
    # Un faux Authentication-Results en 2e position (forgé) doit être rejeté.
    forge = EmailMessage()
    forge["From"] = "moi@perso.fr"
    forge["Subject"] = "Estran"
    forge["Authentication-Results"] = "mx.ex.fr; dkim=fail header.d=perso.fr"
    forge["Authentication-Results"] = "mx.forge; dkim=pass header.d=perso.fr"
    forge.set_content("/arret")
    assert canal._lire(forge) is None

    # BODY.PEEK[] : un mail ignoré n'est pas marqué \Seen, un mail retenu l'est.
    valide = courriel("moi@perso.fr", "Estran", "/statut", "mx; dkim=pass header.d=perso.fr")
    ignore = courriel("inconnu@autre.fr", "Newsletter", "Promo", "mx; dkim=pass header.d=autre.fr")
    appels_fetch: list[tuple[str, str]] = []
    appels_store: list[tuple[str, str, str]] = []

    class FausseBoite:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> Any:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def login(self, u: str, p: str) -> None:
            pass

        def select(self, b: str) -> None:
            pass

        def search(self, *args: Any) -> tuple[str, list[bytes]]:
            return "OK", [b"1 2"]

        def fetch(self, num: str, spec: str) -> tuple[str, list[tuple[bytes, bytes]]]:
            appels_fetch.append((num, spec))
            brut = ignore.as_bytes() if num == "1" else valide.as_bytes()
            return "OK", [(b"1", brut)]

        def store(self, num: str, op: str, flag: str) -> None:
            appels_store.append((num, op, flag))

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FausseBoite)
    recus = canal._relever_sync()
    assert len(recus) == 1 and recus[0].texte == "/statut"
    assert all(spec == "(BODY.PEEK[])" for _, spec in appels_fetch)
    assert appels_store == [("2", "+FLAGS", "\\Seen")]
