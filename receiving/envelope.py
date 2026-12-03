from dataclasses import dataclass

from lines.samples import parse_samples
from radio_runtime import Problem, ROLES, beat_number, fields, identifier, opening_identity, seal_identity


@dataclass(frozen=True)
class BeatEnvelope:
    session: str
    beat: int
    open_id: str
    seal_id: str
    sources: dict[str, str]
    program: tuple[int, ...]
    tracks: dict[str, tuple[int, ...]]

    def to_document(self):
        return {
            'version': 1, 'session': self.session, 'beat': self.beat,
            'open_id': self.open_id, 'seal_id': self.seal_id, 'sources': dict(self.sources),
            'program': list(self.program), 'tracks': {role: list(track) for role, track in self.tracks.items()},
        }


def parse_envelope(document, session, beat):
    identifier(session, 'session')
    beat_number(beat)
    fields(document, 'version', 'session', 'beat', 'open_id', 'seal_id', 'sources', 'program', 'tracks')
    if type(document['version']) is not int or document['version'] != 1:
        raise Problem(400, 'invalid_envelope', 'Unsupported frozen beat version')
    if identifier(document['session'], 'envelope session') != session or beat_number(document['beat']) != beat:
        raise Problem(400, 'invalid_envelope', 'Frozen beat identity disagrees with the request')
    sources = fields(document['sources'], *ROLES)
    for role, source in sources.items():
        identifier(source, role)
    if len(set(sources.values())) != len(ROLES):
        raise Problem(400, 'invalid_envelope', 'Source lines must be distinct')
    open_id = opening_identity(session, sources)
    seal_id = seal_identity(open_id, beat)
    if document['open_id'] != open_id or document['seal_id'] != seal_id:
        raise Problem(400, 'invalid_envelope', 'Opening or sealing provenance is inconsistent')
    program = parse_samples(document['program'])
    raw_tracks = fields(document['tracks'], *ROLES)
    tracks = {role: parse_samples(raw_tracks[role], len(program)) for role in ROLES}
    if any(sum(group) != total for group, total in zip(zip(*tracks.values(), strict=True), program, strict=True)):
        raise Problem(400, 'invalid_envelope', 'Frozen contributions do not match the program sound')
    return BeatEnvelope(session, beat, open_id, seal_id, dict(sources), program, tracks)
