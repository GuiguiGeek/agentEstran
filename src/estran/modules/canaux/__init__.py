"""Canaux vers le propriétaire (lot 4, ADR 0021) : Telegram en principal, e-mail en secours
(EF-HUM-06). Chaque canal implémente le contrat ``Canal`` 0.2.0 et ne remet que les messages
des expéditeurs autorisés (EF-HUM-10, ET-SEC-08)."""

from estran.modules.canaux.email import CanalEmail
from estran.modules.canaux.secours import CanalSecours, assembler_canal, lire_secret
from estran.modules.canaux.telegram import CanalTelegram

__all__ = ["CanalEmail", "CanalSecours", "CanalTelegram", "assembler_canal", "lire_secret"]
