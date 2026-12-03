from lines.samples import parse_samples
from review.program_source import fetch_program_range
from radio_runtime import Problem, ROLES, beat_number, beat_range, fields, identifier, opening_identity, seal_identity


def build_program_index(bridge_url, session, first, last):
    beat_range(first, last)
    response = fetch_program_range(bridge_url, session, first, last)
    try:
        fields(response, 'session', 'first', 'last', 'beats')
        if (response['session'] != session or beat_number(response['first']) != first or
                beat_number(response['last']) != last):
            raise ValueError('Program response has a different range')
        beats = response['beats']
        if not isinstance(beats, list) or len(beats) != last - first + 1:
            raise ValueError('Program range is incomplete')
        common_open_id = None
        for number, item in enumerate(beats, first):
            fields(item, 'session', 'beat', 'sources', 'open_id', 'seal_id', 'sound')
            if item['session'] != session or beat_number(item['beat']) != number:
                raise ValueError('Program beat is outside the expected order')
            sources = fields(item['sources'], *ROLES)
            for role, source in sources.items():
                identifier(source, role)
            if len(set(sources.values())) != len(ROLES):
                raise ValueError('Program lines must be distinct')
            open_id = opening_identity(session, sources)
            if item['open_id'] != open_id or item['seal_id'] != seal_identity(open_id, number):
                raise ValueError('Program beat has invalid provenance')
            if common_open_id is not None and open_id != common_open_id:
                raise ValueError('Program range crosses opening identities')
            common_open_id = open_id
            parse_samples(item['sound'])
    except (Problem, ValueError) as exc:
        raise Problem(502, 'invalid_program', 'Formal range coverage or provenance is inconsistent') from exc
    return beats
