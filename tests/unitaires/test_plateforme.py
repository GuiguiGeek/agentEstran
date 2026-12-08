from pathlib import Path

import pytest

from estran.modules.plateforme import PlateformeLocale, detecter_systeme


def test_detection_du_systeme_courant() -> None:
    assert detecter_systeme() in {"windows", "macos", "linux", "raspberrypi"}


@pytest.mark.parametrize(
    ("systeme", "env", "attendu"),
    [
        ("windows", {"LOCALAPPDATA": "C:/Users/a/AppData/Local", "USERPROFILE": "C:/Users/a"},
         Path("C:/Users/a/AppData/Local/Estran")),
        ("macos", {"HOME": "/Users/a"}, Path("/Users/a/Library/Application Support/Estran")),
        ("linux", {"HOME": "/home/a"}, Path("/home/a/.local/share/estran")),
        ("linux", {"HOME": "/home/a", "XDG_DATA_HOME": "/srv/x"}, Path("/srv/x/estran")),
        ("raspberrypi", {"HOME": "/home/pi"}, Path("/home/pi/.local/share/estran")),
    ],
)  # fmt: skip
def test_dossier_de_donnees_par_systeme(systeme: str, env: dict[str, str], attendu: Path) -> None:
    assert PlateformeLocale(systeme=systeme, env=env).dossier_donnees() == attendu
