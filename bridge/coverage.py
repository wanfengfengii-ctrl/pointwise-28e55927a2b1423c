from dataclasses import dataclass

from bridge.intake import read_beat_inputs
from lines.session import read_open_sources
from radio_runtime import ROLES


@dataclass(frozen=True)
class BeatCoverage:
    sources: dict[str, str]
    tracks: dict[str, list[int]]
    missing_roles: tuple[str, ...]


def check_coverage(connection, session, beat):
    sources = read_open_sources(connection, session)
    inputs = read_beat_inputs(connection, session, beat)
    tracks = {role: inputs[sources[role]] for role in ROLES if sources[role] in inputs}
    missing_roles = tuple(role for role in ROLES if role not in tracks)
    return BeatCoverage(sources, tracks, missing_roles)
