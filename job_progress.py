"""Shared progress state & formatting for long-running WordArc jobs."""

from __future__ import annotations

from dataclasses import dataclass, field
import time


def format_duration(seconds: float) -> str:
    """Compact human duration for elapsed/remaining readouts."""
    total = max(0, int(round(seconds)))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    if minutes:
        return f"{minutes}:{secs:02d}"
    return f"{secs} s"


def format_duration_tr(seconds: float, lang: str = "en") -> str:
    """Locale-aware compact duration string."""
    total = max(0, int(round(seconds)))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if lang == "tr":
        if hours:
            return f"{hours} sa {minutes} dk"
        if minutes:
            return f"{minutes} dk {secs:02d} sn"
        return f"{secs} sn"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_speed(rate: float, lang: str = "en") -> str:
    """Real-time multiplier like '2,4×' (TR) or '2.4×' (EN)."""
    text = f"{rate:.1f}"
    if lang == "tr":
        text = text.replace(".", ",")
    return f"{text}×"


@dataclass
class JobProgress:
    """Snapshot pushed to the bottom progress bar (left of Save)."""

    job_id: str
    title: str
    stage: str
    percent: float | None = None      # 0..100 when determinate, None when indeterminate
    done_seconds: float = 0.0
    total_seconds: float = 0.0
    speed: float | None = None        # e.g. 2.4 means 2.4x real time
    eta_seconds: float | None = None
    elapsed_seconds: float | None = None
    done_items: int = 0
    total_items: int = 0
    cancellable: bool = False
    detail: str = ""
    active: bool = True
    failed: bool = False
    timestamp: float = field(default_factory=time.monotonic)


def eta_from_fraction(elapsed: float, fraction: float) -> float | None:
    """Estimate remaining seconds from elapsed time and completed fraction."""
    if elapsed < 0.5 or fraction <= 0.02 or fraction >= 1.0:
        return None
    return max(0.0, elapsed * (1.0 - fraction) / fraction)
