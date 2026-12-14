from dataclasses import dataclass


@dataclass(frozen=True)
class Loan:
    """A deployment permits a temporary transfer of shared writes between two roots."""

    lender: str
    borrower: str


@dataclass(frozen=True)
class ResourcePolicy:
    """Per-behavior conflict handling. The profile owns loan and interruption permissions."""

    wait: bool = False
    yield_to_optional: bool = False


@dataclass(frozen=True)
class Interrupt:
    """A requester may end a conflicting owner. Automatic requests require opt-in."""

    requester: str
    owner: str
    automatic: bool = False
