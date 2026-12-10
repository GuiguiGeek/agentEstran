"""Assistant de premier lancement (EF-INS-03 à 06, EF-INS-09, EF-THM-11, ADR 0043).

- :mod:`.service` : état des étapes (``<racine>/assistant.json``) et actions de chacune ;
- :mod:`.machine` : détection de la machine et profil matériel proposé ;
- :mod:`.verifications` : clés d'API, serveur de modèles local, Telegram, dossier source ;
- :mod:`.yaml_edition` : modification des fichiers de configuration sans perte de
  commentaires.
"""

from estran.modules.assistant.service import ETAPES, Assistant, affectations

__all__ = ["ETAPES", "Assistant", "affectations"]
