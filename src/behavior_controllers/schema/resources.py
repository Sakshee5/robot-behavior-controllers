from dataclasses import dataclass, field


@dataclass(frozen=True)
class Loan:
    """A deployment permits a temporary transfer of shared writes between two roots."""

    lender: str
    borrower: str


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
    deferred: dict[str, dict[str, str]] = field(default_factory=dict)
    lends_to: dict[str, list[str]] = field(default_factory=dict)
    borrows_from: dict[str, list[str]] = field(default_factory=dict)
    interrupts: dict[str, ResolvedInterrupt] = field(default_factory=dict)
    interruptible_by: dict[str, ResolvedInterrupt] = field(default_factory=dict)

    def loanable_writes(self) -> set[str]:
        """Required and deferred writes can transfer while held. Optional grants are revocable."""
        return {key for claims in (self.required, *self.deferred.values())
                for key, mode in claims.items() if mode == "write"}

    def conflicts_with(self, other: "ResolvedResources") -> list[str]:
        """Required overlaps that cannot be shared by two roots."""
        return sorted(key for key, mode in self.required.items()
                      if key in other.required and "write" in (mode, other.required[key]))
