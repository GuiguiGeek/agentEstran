"""Permet « python -m estran », utilisé notamment par le démarrage automatique."""

import sys

from estran.certificats import utiliser_magasin_systeme


def _lancer() -> int:
    # HTTPS avec les certificats du système, dans chaque processus (ADR 0053).
    utiliser_magasin_systeme()
    if len(sys.argv) > 1 and sys.argv[1] in ("agent", "sous-agent"):
        # Processus lancés par le superviseur : entrée légère, sans la CLI complète (ADR 0052).
        from estran.cli_processus import main as main_processus

        return main_processus(sys.argv[1:])
    from estran.cli import main

    return main()


raise SystemExit(_lancer())
