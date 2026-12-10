"""Permet « python -m estran », utilisé notamment par le démarrage automatique."""

import sys

if len(sys.argv) > 1 and sys.argv[1] in ("agent", "sous-agent"):
    # Processus lancés par le superviseur : entrée légère, sans la CLI complète (ADR 0052).
    from estran.cli_processus import main as main_processus

    raise SystemExit(main_processus(sys.argv[1:]))

from estran.cli import main

raise SystemExit(main())
