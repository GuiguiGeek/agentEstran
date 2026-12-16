"""EF-OUT-05, ET-SBX-01 à 04 : bac à sable par plateforme et mandataire filtrant."""

import asyncio
import base64
import sys
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from estran.core.bac_a_sable import (
    Mecanisme,
    choisir_mecanisme,
    domaine_autorise,
    lire_demande,
)
from estran.core.outils import IMAGE_PAR_DEFAUT, ConfigBac, LimitesBac
from estran.interfaces import BacASable
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.modules.bac_a_sable import (
    BacBubblewrap,
    BacConteneur,
    BacRestreint,
    BacWSL,
    MandataireFiltrant,
    creer_bac_a_sable,
    detecter_mecanismes,
)
from estran.modules.bac_a_sable.mecanismes import chemin_wsl, profil_sandbox_exec
from estran.modules.plateforme import detecter_systeme


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def test_choix_du_mecanisme() -> None:
    assert choisir_mecanisme(["bubblewrap", "docker", "restreint"]) is Mecanisme.DOCKER
    assert choisir_mecanisme([]) is Mecanisme.RESTREINT
    assert choisir_mecanisme(["docker"], "restreint") is Mecanisme.RESTREINT
    with pytest.raises(ErreurConfiguration, match="indisponible"):
        choisir_mecanisme(["bubblewrap"], "podman")
    assert not Mecanisme.RESTREINT.isolation_forte and Mecanisme.WSL.isolation_forte


def test_liste_blanche_de_domaines() -> None:
    liste = ["pypi.org", "*.exemple.org"]
    assert domaine_autorise("PyPI.org.", liste)
    assert domaine_autorise("exemple.org", liste) and domaine_autorise("a.b.exemple.org", liste)
    assert not domaine_autorise("files.pypi.org", liste)
    assert not domaine_autorise("exemple.org.evil.com", liste)


def test_lecture_de_la_demande(tmp_path: Path) -> None:
    demande = lire_demande(
        {"duree_s": 5, "inconnue": 1, "montages": [{"source": str(tmp_path), "nom": "d"}],
         "reseau": ["B.org", "a.org"]},
        LimitesBac(),
    )  # fmt: skip
    assert demande.limites.duree_s == 5 and demande.limites.memoire_mo == 1024
    assert demande.montages[0].cible == "/dossiers/d" and not demande.montages[0].ecriture
    assert demande.reseau == ("a.org", "b.org")
    with pytest.raises(ErreurConfiguration):
        lire_demande({"montages": [{"source": "/", "nom": "travail"}]}, LimitesBac())


def test_detection_et_creation_selon_la_config(tmp_path: Path) -> None:
    disponibles = detecter_mecanismes(detecter_systeme())
    assert disponibles[-1] == "restreint"
    bac = creer_bac_a_sable(ConfigBac(mecanisme="restreint"), tmp_path, "linux", disponibles)
    assert isinstance(bac, BacASable) and not bac.isolation_forte


@pytest.mark.skipif(sys.platform == "win32", reason="commandes POSIX")
def test_et_sbx_01_restreint_delai_sortie_et_environnement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ESTRAN_SECRET_DE_TEST", "fuite")
    bac = BacRestreint(tmp_path, LimitesBac(duree_s=2, sortie_ko=1))

    async def scenario() -> None:
        id_bac = await bac.preparer({"travail": str(tmp_path / "ignore")})
        dossier = bac.dossier_hote(id_bac)
        assert dossier.parent == tmp_path / "bacs"  # dossier jetable, même avec « travail »
        r = await bac.executer(id_bac, ["sh", "-c", "env; echo x > f.txt; yes | head -c 5000"])
        assert r["code"] == 0 and r["tronque"] and len(r["sortie"]) == 1024
        assert "ESTRAN_SECRET_DE_TEST" not in r["sortie"]
        assert await bac.recuperer(id_bac, "/travail/f.txt") == b"x\n"
        with pytest.raises(ErreurPermanente):
            await bac.recuperer(id_bac, "../../etc/passwd")
        lent = await bac.executer(id_bac, ["sh", "-c", "sleep 30 & sleep 30"])
        assert lent["delai_depasse"] and lent["duree_s"] < 15
        await bac.detruire(id_bac)
        assert not dossier.exists()

    run(scenario())


def _essai_isolation(bac: Any, tmp_path: Path) -> None:
    lecture = tmp_path / "lecture"
    lecture.mkdir()
    (lecture / "a.txt").write_text("lu", encoding="utf-8")
    temoin = tmp_path / "hors" / "temoin.txt"
    temoin.parent.mkdir()
    temoin.write_text("secret", encoding="utf-8")
    travail = tmp_path / "travail"
    programme = f"""
import os, socket
print(os.getcwd(), open('/dossiers/lecture/a.txt').read())
open('sortie.txt', 'w').write('ok')
try:
    open('/dossiers/lecture/b.txt', 'w'); print('ECRITURE')
except OSError:
    print('lecture seule')
print('TEMOIN' if os.path.exists({str(temoin)!r}) else 'temoin cache')
try:
    socket.create_connection(('example.org', 443), timeout=3); print('RESEAU')
except OSError:
    print('reseau coupe')
"""

    async def scenario() -> dict[str, Any]:
        id_bac = await bac.preparer(
            {"duree_s": 60, "travail": str(travail),
             "montages": [{"source": str(lecture), "nom": "lecture"}]}
        )  # fmt: skip
        try:
            return await bac.executer(id_bac, ["python3", "-c", programme])  # type: ignore[no-any-return]
        finally:
            await bac.detruire(id_bac)

    r = run(scenario())
    assert r["code"] == 0, r["erreurs"]
    assert r["sortie"].split("\n")[:4] == [
        "/travail lu",
        "lecture seule",
        "temoin cache",
        "reseau coupe",
    ]
    assert (travail / "sortie.txt").read_text() == "ok"  # dossier de travail persistant


def _bwrap_ok() -> bool:
    return (
        "bubblewrap" in detecter_mecanismes("linux") if sys.platform.startswith("linux") else False
    )


def _docker_ok() -> bool:
    return "docker" in detecter_mecanismes(detecter_systeme()) and sys.platform.startswith("linux")


@pytest.mark.skipif(not _bwrap_ok(), reason="bubblewrap indisponible")
def test_et_sbx_02_03_bubblewrap_isole(tmp_path: Path) -> None:
    _essai_isolation(BacBubblewrap(tmp_path / "bacs"), tmp_path)


@pytest.mark.skipif(not _docker_ok(), reason="Docker indisponible")
def test_et_sbx_02_03_conteneur_isole(tmp_path: Path) -> None:
    _essai_isolation(BacConteneur(tmp_path / "bacs", image=IMAGE_PAR_DEFAUT), tmp_path)


@pytest.mark.skipif(not _bwrap_ok(), reason="bubblewrap indisponible")
def test_et_sbx_02_liste_blanche_par_le_mandataire_bubblewrap(tmp_path: Path) -> None:
    programme = """
import urllib.request
for h in ('http://interdit.invalid/', 'http://autorise.invalid/'):
    try: urllib.request.urlopen(h, timeout=5)
    except Exception as e: print(getattr(e, 'code', None), e.reason if hasattr(e, 'reason') else e)
"""
    bac = BacBubblewrap(tmp_path / "bacs")

    async def scenario() -> dict[str, Any]:
        id_bac = await bac.preparer({"reseau": ["autorise.invalid"]})
        try:
            return await bac.executer(id_bac, ["python3", "-c", programme])  # type: ignore[no-any-return]
        finally:
            await bac.detruire(id_bac)

    sortie = run(scenario())["sortie"]
    assert "403 Domaine non autorisé : interdit.invalid" in sortie
    assert "403 Adresse non publique ou introuvable : autorise.invalid" in sortie


def test_et_sbx_04_image_epinglee_multi_architecture() -> None:
    assert "@sha256:" in IMAGE_PAR_DEFAUT
    with pytest.raises(ValueError, match="épinglée"):
        ConfigBac(image="python:3.12-slim")


def test_lignes_de_commande_wsl_et_profil_macos(tmp_path: Path) -> None:
    assert chemin_wsl(r"C:\Users\moi\travail") == "/mnt/c/Users/moi/travail"
    bac = BacWSL(tmp_path, executable="wsl.exe")

    async def lancement() -> list[str]:
        id_bac = await bac.preparer({})
        try:
            return (await bac._lancement(bac._bac(id_bac), ["python3", "-V"])).argv
        finally:
            await bac.detruire(id_bac)

    argv = run(lancement())
    assert argv[:3] == ["wsl.exe", "-e", "prlimit"] and "bwrap" in argv
    assert "--unshare-all" in argv and argv[-2:] == ["python3", "-V"]
    with pytest.raises(ErreurConfiguration, match="WSL"):
        run(bac.preparer({"reseau": ["pypi.org"]}))

    profil = profil_sandbox_exec(tmp_path, [(tmp_path / "docs", False)], 4321)
    assert "(deny network*)" in profil and '(remote ip "localhost:4321")' in profil
    assert f'(allow file-write* (subpath "{tmp_path}")' in profil
    assert f'(subpath "{tmp_path / "docs"}")' in profil.split("(deny file-write*)")[0]


# --- Mandataire --------------------------------------------------------------------------------


async def _demande(port: int, texte: str) -> bytes:
    lecteur, ecrivain = await asyncio.open_connection("127.0.0.1", port)
    ecrivain.write(texte.encode())
    await ecrivain.drain()
    reponse = await asyncio.wait_for(lecteur.read(4096), 5)
    ecrivain.close()
    return reponse


def test_mandataire_jeton_liste_blanche_et_tunnel(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        async def echo(lu: asyncio.StreamReader, e: asyncio.StreamWriter) -> None:
            e.write(b"echo:" + await lu.read(100))
            await e.drain()
            e.close()

        serveur = await asyncio.start_server(echo, "127.0.0.1", 0)
        port_echo = serveur.sockets[0].getsockname()[1]
        mandataire = MandataireFiltrant(["autorise.test"], ports_autorises={80, 443, port_echo})
        await mandataire.demarrer()

        async def resoudre(hote: str, port: int) -> str | None:
            return "127.0.0.1" if hote == "autorise.test" else None

        monkeypatch.setattr(mandataire, "_resoudre", resoudre)
        jeton = base64.b64encode(f"estran:{mandataire.jeton}".encode()).decode()
        auth = f"Proxy-Authorization: Basic {jeton}\r\n"
        try:
            sans = await _demande(mandataire.port, "CONNECT autorise.test:443 HTTP/1.1\r\n\r\n")
            assert sans.startswith(b"HTTP/1.1 407")
            refuse = await _demande(
                mandataire.port, f"CONNECT ailleurs.test:443 HTTP/1.1\r\n{auth}\r\n"
            )
            assert refuse.startswith(b"HTTP/1.1 403")
            lecteur, ecrivain = await asyncio.open_connection("127.0.0.1", mandataire.port)
            ecrivain.write(f"CONNECT autorise.test:{port_echo} HTTP/1.1\r\n{auth}\r\n".encode())
            await ecrivain.drain()
            assert (await lecteur.readuntil(b"\r\n\r\n")).startswith(b"HTTP/1.1 200")
            ecrivain.write(b"salut")
            await ecrivain.drain()
            assert await asyncio.wait_for(lecteur.read(100), 5) == b"echo:salut"
            ecrivain.close()
        finally:
            await mandataire.arreter()
            serveur.close()

    run(scenario())


def test_mandataire_refuse_les_adresses_privees() -> None:
    assert run(MandataireFiltrant._resoudre("localhost", 80)) is None


def test_mandataire_analyse_connect_et_filtre_les_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    from estran.modules.bac_a_sable.mandataire import _analyser_connect

    assert _analyser_connect("exemple.org") == ("exemple.org", 443)
    assert _analyser_connect("exemple.org:8443") == ("exemple.org", 8443)
    assert _analyser_connect("[2001:db8::1]:443") == ("2001:db8::1", 443)
    assert _analyser_connect("[2001:db8::1]") == ("2001:db8::1", 443)
    assert _analyser_connect("") is None

    async def scenario() -> bytes:
        mandataire = MandataireFiltrant(["autorise.test"])
        await mandataire.demarrer()
        jeton = base64.b64encode(f"estran:{mandataire.jeton}".encode()).decode()
        auth = f"Proxy-Authorization: Basic {jeton}\r\n"
        try:
            return await _demande(
                mandataire.port, f"CONNECT autorise.test:22 HTTP/1.1\r\n{auth}\r\n"
            )
        finally:
            await mandataire.arreter()

    reponse = run(scenario())
    assert reponse.startswith(b"HTTP/1.1 403")
    assert b"bac_a_sable.ports" in reponse


def test_ports_du_mandataire_configurables(tmp_path: Path) -> None:
    """Issue #119 : ``bac_a_sable.ports`` atteint le bac et ses mandataires."""
    assert ConfigBac().ports == [80, 443]
    config = ConfigBac(mecanisme="restreint", ports=[8443, 80, 443, 8443])
    assert config.ports == [80, 443, 8443]
    bac = creer_bac_a_sable(config, tmp_path, "linux", ["restreint"])
    assert bac.ports_autorises == frozenset({80, 443, 8443})
    with pytest.raises(ValidationError):
        ConfigBac(ports=[0])
    with pytest.raises(ValidationError):
        ConfigBac(ports=[])


def test_relais_half_close_et_python_gele(monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    import sys

    from estran.modules.bac_a_sable.mecanismes import RELAIS, _python_relais

    assert "SHUT_WR" in RELAIS and "SHUT_RDWR" not in RELAIS
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(shutil, "which", lambda _nom: None)
    with pytest.raises(ErreurConfiguration, match="Python"):
        _python_relais()


def test_processus_conserve_tampon_sur_timeout_vidange(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from estran.modules.bac_a_sable import processus as mod_proc

    async def scenario() -> Any:
        lecteur = asyncio.StreamReader()
        lecteur.feed_data(b"debut utile\n")
        tampon = bytearray()
        tache = asyncio.create_task(mod_proc._lire(lecteur, 1024, tampon))
        await asyncio.sleep(0.02)
        tache.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await tache
        return bytes(tampon)

    import contextlib

    assert run(scenario()) == b"debut utile\n"


@pytest.mark.skipif(sys.platform == "win32", reason="limites POSIX")
def test_limites_posees_par_le_lanceur_sans_preexec_fn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #122 : pas de ``preexec_fn`` ; le lanceur pose les limites puis ``exec``."""
    from estran.modules.bac_a_sable import processus as mod_proc

    vus: list[dict[str, Any]] = []
    origine = asyncio.create_subprocess_exec

    async def espion(*args: Any, **options: Any) -> Any:
        vus.append(options)
        return await origine(*args, **options)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", espion)
    limites = mod_proc.LimitesPosix(cpu_s=7, fichier_octets=4096, memoire_octets=2**31)
    lire = (
        "import resource as r; print(r.getrlimit(r.RLIMIT_CPU)[0],"
        " r.getrlimit(r.RLIMIT_FSIZE)[0], r.getrlimit(r.RLIMIT_CORE)[0])"
    )
    resultat = run(
        mod_proc.lancer(
            [sys.executable, "-c", lire], dossier=None, env=None, duree_s=30,
            sortie_max=4096, limites=limites,
        )
    )  # fmt: skip
    assert resultat.code == 0, resultat.erreurs
    assert resultat.sortie.split() == ["7", "4096", "0"]
    assert all("preexec_fn" not in options for options in vus)
    introuvable = run(
        mod_proc.lancer(
            ["commande-estran-introuvable"], dossier=None, env=None, duree_s=30,
            sortie_max=4096, limites=limites,
        )
    )  # fmt: skip
    assert introuvable.code == 127 and "commande-estran-introuvable" in introuvable.erreurs


def test_taskkill_ne_bloque_pas_la_boucle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue #122 : sous Windows, ``taskkill`` passe par un sous-processus asynchrone."""
    from estran.modules.bac_a_sable import processus as mod_proc

    lances: list[tuple[str, ...]] = []

    class FauxTueur:
        async def wait(self) -> int:
            await asyncio.sleep(0.2)
            return 0

    async def faux_exec(*args: str, **_options: Any) -> FauxTueur:
        lances.append(args)
        return FauxTueur()

    class FauxProcessus:
        pid = 4242
        returncode = None

        def kill(self) -> None:
            pass

    monkeypatch.setattr(mod_proc.sys, "platform", "win32")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", faux_exec)

    async def scenario() -> int:
        battements = 0

        async def battre() -> None:
            nonlocal battements
            while True:
                battements += 1
                await asyncio.sleep(0.01)

        tache = asyncio.create_task(battre())
        await mod_proc._tuer(FauxProcessus())  # type: ignore[arg-type]
        tache.cancel()
        return battements

    assert run(scenario()) >= 5  # la boucle a continué pendant taskkill
    assert lances == [("taskkill", "/T", "/F", "/PID", "4242")]
