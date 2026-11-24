"""Photo event policy: metadata proximity, without a visual/semantic similarity gate."""

from dataclasses import dataclass
from datetime import datetime
from math import asin, cos, radians, sin, sqrt

from sentrix.domain.media.capture_time import elapsed_seconds


@dataclass(frozen=True)
class PhotoEventPolicy:
    gap_minutes: float = 30
    radius_m: float = 200
    max_span_minutes: float = 120

    def accepts(
        self,
        *,
        captured: datetime,
        start: datetime,
        end: datetime,
        latitude: float,
        longitude: float,
        anchor_latitude: float,
        anchor_longitude: float,
    ) -> bool:
        if (captured.utcoffset() is None) != (start.utcoffset() is None):
            return False
        gap = max(elapsed_seconds(start, captured), elapsed_seconds(captured, end), 0) / 60
        span = (
            max(elapsed_seconds(end, start), elapsed_seconds(captured, start), elapsed_seconds(end, captured))
            / 60
        )
        p, q = radians(latitude), radians(anchor_latitude)
        dl = radians(longitude - anchor_longitude)
        distance = 12742000 * asin(min(1, sqrt(sin((p - q) / 2) ** 2 + cos(p) * cos(q) * sin(dl / 2) ** 2)))
        return gap <= self.gap_minutes and span <= self.max_span_minutes and distance <= self.radius_m
