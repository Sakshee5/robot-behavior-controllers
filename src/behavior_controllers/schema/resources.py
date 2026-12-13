from dataclasses import dataclass


@dataclass(frozen=True)
class ResourcePolicy:
    """Peer permissions are bilateral. Child delegation follows the composition tree."""

    lends_to: tuple[str, ...] = ()
    borrows_from: tuple[str, ...] = ()
    interrupts: tuple[str, ...] = ()
    interruptible_by: tuple[str, ...] = ()
    priority: int = 0
    wait: bool = False
