from radio_runtime import Problem


def parse_samples(value, expected_length=None):
    if not isinstance(value, list) or not value or any(type(sample) is not int for sample in value):
        raise Problem(400, 'invalid_samples', 'Samples must be a nonempty integer array')
    if expected_length is not None and len(value) != expected_length:
        raise Problem(400, 'sample_length', 'Samples must match the length of this beat')
    return tuple(value)
