"""Erreurs typées partagées par tous les modules (ET-CTR-03).

Le type d'erreur pilote les réessais, les replis et les escalades.
"""


class ErreurEstran(Exception):
    """Racine de toutes les erreurs d'Estran."""


class ErreurTemporaire(ErreurEstran):
    """Panne passagère : réessai avec délai exponentiel puis repli (ET-BCL-02)."""


class ErreurQuota(ErreurEstran):
    """Limite de débit ou budget atteint : attente ou bascule de modèle."""


class ErreurPermanente(ErreurEstran):
    """Échec qui ne disparaîtra pas en réessayant."""


class ErreurConfiguration(ErreurEstran):
    """Configuration invalide : indique le fichier, l'emplacement et la correction attendue."""


class ErreurSecurite(ErreurEstran):
    """Action refusée par la politique de sécurité ou d'approbation."""


class CarteIntrouvable(ErreurPermanente):
    """Aucune carte ne porte cet identifiant."""


class TransitionInterdite(ErreurPermanente):
    """Transition refusée par la machine d'états du kanban (EF-KAN-02, 06, 07)."""


class DependanceCyclique(ErreurPermanente):
    """La dépendance demandée fermerait un cycle dans le graphe des cartes."""


class ConflitConcurrent(ErreurTemporaire):
    """La carte a changé ou est verrouillée par un autre agent : relire puis réessayer."""
