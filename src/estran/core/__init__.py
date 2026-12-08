"""Noyau d'Estran : boucle, ordonnanceur, chargeur de modules, configuration, événements.

Règle d'architecture (ET-ARC-01) : le noyau ne dépend que de ``estran.interfaces``,
jamais de ``estran.modules`` ni d'une bibliothèque d'implémentation. Un test
automatique (tests/architecture) le vérifie.
"""
