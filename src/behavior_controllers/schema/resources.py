from dataclasses import dataclass, field


@dataclass(frozen=True)
class Loan:
    """A deployment permits a temporary transfer of shared writes between two roots."""

    lender: str
    borrower: str
    background: bool = False


@dataclass(frozen=True, kw_only=True)
class ResourcePolicy:
    """Per-behavior conflict handling. The profile owns loan and interruption permissions."""

    wait: bool = False
    yield_to_optional: bool = False


@dataclass(frozen=True, kw_only=True)
class Resources:
    """Only local policy is authored. The resolver fills in claims and permissions."""

    policy: ResourcePolicy = field(default_factory=ResourcePolicy)


@dataclass(frozen=True)
class Interrupt:
    """A requester may end a conflicting owner. Automatic requests require opt-in."""

    requester: str
    owner: str
    automatic: bool = False


@dataclass(frozen=True)
class ResolvedInterrupt:
    resources: list[str]
    automatic: bool


@dataclass
class ResolvedResources:
    """Effective claims and directional permissions for one deployed behavior."""

    policy: ResourcePolicy
    required: dict[str, str] = field(default_factory=dict)
    optional: dict[str, dict[str, str]] = field(default_factory=dict)
    lends_to: dict[str, list[str]] = field(default_factory=dict)
    background_borrowers: list[str] = field(default_factory=list)
    borrows_from: dict[str, list[str]] = field(default_factory=dict)
    interrupts: dict[str, ResolvedInterrupt] = field(default_factory=dict)
    interruptible_by: dict[str, ResolvedInterrupt] = field(default_factory=dict)

    def required_writes(self) -> set[str]:
        return {key for key, mode in self.required.items() if mode == "write"}

    def conflicts_with(self, other: "ResolvedResources") -> list[str]:
        """Required overlaps that cannot be shared by two roots."""
        return sorted(key for key, mode in self.required.items()
                      if key in other.required and "write" in (mode, other.required[key]))
