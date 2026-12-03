from receiving.envelope import BeatEnvelope


def select_monitor_sound(envelope: BeatEnvelope, partition: str) -> tuple[int, ...] | None:
    if partition == 'closed':
        roles = ('b', 'remote')
    elif partition == 'open':
        roles = ('remote',)
    else:
        raise ValueError('Unexpected persisted partition state')
    if any(role not in envelope.tracks for role in roles):
        return None
    return tuple(sum(samples) for samples in zip(*(envelope.tracks[role] for role in roles), strict=True))
