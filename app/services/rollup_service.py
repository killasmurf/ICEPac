"""Shared estimate arithmetic.

Every total, range, exposure and local content figure in ICEPac comes from this
module, so a page, a dashboard and a report can never disagree about the same
project. Values are returned unrounded; callers round once, for display.

Costs are treated as independent: the standard deviation of a group is the root
sum of squares of its lines, never the sum of their standard deviations.
"""

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, Hashable, Iterable, List, Optional, Tuple

Z_80 = 1.28  # z-score for an 80% confidence interval

# A closed risk can no longer cost anything, so it leaves the exposure totals.
CLOSED_RISK_STATUS = "closed"


def _num(value: Any) -> float:
    return float(value or 0)


def is_open_risk(status: Optional[str]) -> bool:
    """True for every status except "closed" (a mitigated risk still counts)."""
    return (status or "open").strip().lower() != CLOSED_RISK_STATUS


def confidence_80(pert: float, std_dev: float) -> Tuple[float, float]:
    """80% confidence interval around a PERT estimate."""
    return pert - Z_80 * std_dev, pert + Z_80 * std_dev


def combine_std_dev(values: Iterable[float]) -> float:
    """Combine the standard deviations of independent parts."""
    return math.sqrt(sum(v * v for v in values))


@dataclass(frozen=True)
class LineCost:
    """One assignment's figures. ``duty`` is recorded even when not included."""

    best: float
    likely: float
    worst: float
    base_pert: float  # before duty
    duty: float  # base_pert x import content % x duty %
    aii: float
    imported: float

    @property
    def pert(self) -> float:
        return (self.best + 4 * self.likely + self.worst) / 6

    @property
    def std_dev(self) -> float:
        return (self.worst - self.best) / 6

    @property
    def unclassified(self) -> float:
        """Cost stated as neither Australian nor imported."""
        return max(self.base_pert - self.aii - self.imported, 0.0)


def cost_line(line: Any, include_duty: bool = False) -> LineCost:
    """Work out one assignment (an ORM object or a row with the same names)."""
    best = _num(line.best_estimate)
    likely = _num(line.likely_estimate)
    worst = _num(line.worst_estimate)
    base_pert = (best + 4 * likely + worst) / 6
    import_share = _num(line.import_content_pct) / 100
    duty_rate = import_share * _num(line.duty_pct) / 100
    factor = 1 + duty_rate if include_duty else 1
    return LineCost(
        best=best * factor,
        likely=likely * factor,
        worst=worst * factor,
        base_pert=base_pert,
        duty=base_pert * duty_rate,
        aii=base_pert * _num(line.aii_pct) / 100,
        imported=base_pert * import_share,
    )


@dataclass
class Rollup:
    """Totals for any set of assignments."""

    best: float = 0.0
    likely: float = 0.0
    worst: float = 0.0
    pert: float = 0.0
    variance: float = 0.0
    count: int = 0
    base_pert: float = 0.0
    duty: float = 0.0
    aii: float = 0.0
    imported: float = 0.0
    unclassified: float = 0.0

    def add(self, line: LineCost) -> None:
        self.best += line.best
        self.likely += line.likely
        self.worst += line.worst
        self.pert += line.pert
        self.variance += line.std_dev**2
        self.count += 1
        self.base_pert += line.base_pert
        self.duty += line.duty
        self.aii += line.aii
        self.imported += line.imported
        self.unclassified += line.unclassified

    @property
    def std_dev(self) -> float:
        return math.sqrt(self.variance)

    @property
    def low(self) -> float:
        return confidence_80(self.pert, self.std_dev)[0]

    @property
    def high(self) -> float:
        return confidence_80(self.pert, self.std_dev)[1]

    def share(self, amount: float) -> Optional[float]:
        """``amount`` as a percentage of cost before duty; None with no cost."""
        return 100 * amount / self.base_pert if self.base_pert else None

    @property
    def aii_pct(self) -> Optional[float]:
        return self.share(self.aii)

    @property
    def import_pct(self) -> Optional[float]:
        return self.share(self.imported)

    @property
    def unclassified_pct(self) -> Optional[float]:
        return self.share(self.unclassified)


def rollup(lines: Iterable[Any], include_duty: bool = False) -> Rollup:
    """Total a set of assignments."""
    total = Rollup()
    for line in lines:
        total.add(cost_line(line, include_duty))
    return total


def rollup_by(
    lines: Iterable[Any],
    key: Callable[[Any], Hashable],
    include_duty: bool = False,
) -> Dict[Hashable, Rollup]:
    """Total assignments per group, keeping first-seen order."""
    groups: Dict[Hashable, Rollup] = {}
    for line in lines:
        groups.setdefault(key(line), Rollup()).add(cost_line(line, include_duty))
    return groups


def local_content_fields(total: Rollup, target_pct: Any = None) -> Dict[str, Any]:
    """Project local content figures, against an optional target percentage."""
    target = float(target_pct) if target_pct is not None else None
    shortfall = None
    if target is not None and total.base_pert:
        shortfall = max(total.base_pert * target / 100 - total.aii, 0.0)
    return {
        "aii_pct": total.aii_pct,
        "import_content_pct": total.import_pct,
        "unclassified_pct": total.unclassified_pct,
        "aii_amount": total.aii,
        "import_content_amount": total.imported,
        "unclassified_amount": total.unclassified,
        "total_duty": total.duty,
        "local_content_target_pct": target,
        "local_content_shortfall": shortfall,
    }


__all__: List[str] = [
    "CLOSED_RISK_STATUS",
    "LineCost",
    "Rollup",
    "Z_80",
    "combine_std_dev",
    "confidence_80",
    "cost_line",
    "is_open_risk",
    "local_content_fields",
    "rollup",
    "rollup_by",
]
