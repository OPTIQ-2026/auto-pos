
"""
Interface entre main_interface.py et la mémoire partagée.
Les fonctions get() et set() permettent de lire et écrire
les variables déclarées dans shm_config.py.
"""

from shm.shm_manager import _read, _write, SHARED_VARIABLES


def get(nom_variable):
    """Lit une variable dans la mémoire partagée."""

    if nom_variable not in SHARED_VARIABLES:
        raise NameError(
            f"La variable '{nom_variable}' n'existe pas dans shm_config.py"
        )

    return _read(nom_variable)


def set(nom_variable, new_value):
    """Écrit une variable dans la mémoire partagée."""

    if nom_variable not in SHARED_VARIABLES:
        raise NameError(
            f"La variable '{nom_variable}' n'existe pas dans shm_config.py"
        )

    _write(nom_variable, new_value)
