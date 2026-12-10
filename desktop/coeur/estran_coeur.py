"""Point d'entrée du cœur gelé par PyInstaller (ET-PLT-01, ADR 0044).

L'exécutable ``estran-coeur`` remplace l'interpréteur Python de l'installation : le
superviseur, les agents, les sous-agents et le bac à sable relancent ``sys.executable`` comme
ils lanceraient ``python``. Ce point d'entrée imite donc les formes d'appel utilisées :

- ``estran-coeur <commande>``            : ``estran <commande>`` ;
- ``estran-coeur -m estran <commande>``  : idem (superviseur, agents, démarrage automatique) ;
- ``estran-coeur -m <module> [args]``    : passerelle des modèles (ADR 0052) ;
- ``estran-coeur -I -c CODE [args]``     : relais réseau du bac à sable ;
- ``estran-coeur -I script.py [args]``   : outil « exécuter du code » hors bac.

Les options d'interpréteur sans effet ici (``-I``, ``-u``, ``-B``, ``-E``, ``-s``) sont
ignorées.
"""

from __future__ import annotations

import multiprocessing
import runpy
import sys

OPTIONS_IGNOREES = frozenset({"-I", "-u", "-B", "-E", "-s", "-S"})


def principal(arguments: list[str]) -> int:
    while arguments and arguments[0] in OPTIONS_IGNOREES:
        arguments = arguments[1:]
    if arguments[:2] == ["-m", "estran"]:
        arguments = arguments[2:]
    elif arguments[:1] == ["-c"] and len(arguments) >= 2:
        sys.argv = ["-c", *arguments[2:]]
        exec(compile(arguments[1], "<string>", "exec"), {"__name__": "__main__"})
        return 0
    elif arguments[:1] == ["-m"] and len(arguments) >= 2:
        sys.argv = [arguments[1], *arguments[2:]]
        runpy.run_module(arguments[1], run_name="__main__", alter_sys=True)
        return 0
    elif arguments and arguments[0].endswith(".py"):
        sys.argv = list(arguments)
        runpy.run_path(arguments[0], run_name="__main__")
        return 0

    sys.argv = ["estran", *arguments]
    if arguments[:1] in (["agent"], ["sous-agent"]):
        # Entrée légère des processus d'agents, comme ``python -m estran`` (ADR 0052).
        from estran.cli_processus import main as main_processus

        return main_processus(arguments)
    from estran.cli import main

    return main()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(principal(sys.argv[1:]))
