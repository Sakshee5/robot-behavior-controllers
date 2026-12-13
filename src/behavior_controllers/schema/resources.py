from dataclasses import dataclass


@dataclass(frozen=True)
class Loan:
    """A deployment permits a temporary transfer of shared writes between two roots."""

    lender: str
    borrower: str


@dataclass(frozen=True)
class ResourcePolicy:
    """Per-behavior conflict handling. The profile owns loan permissions."""

    interrupts: tuple[str, ...] = ()
    interruptible_by: tuple[str, ...] = ()
    priority: int = 0
    wait: bool = False
