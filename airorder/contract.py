"""Air-order (联查) contract: field rules, canonical hashing and event kinds.

The feature cross-checks two independently persisted original actions for one
registered order:

* P -- the field station's real play (``POST /play``) of ``play_beat`` with
  ``play_request_id``; its original is a ``play_receipts`` row.
* C -- the bridge's first sealed formal program (``POST /seal``) of
  ``program_beat``; its original is a ``sealed_beats``/``program_beats`` row.

The two SQLite stores are independent and the host clocks are not synchronized.
Relative order is therefore never taken from wall-clock timestamps.  Instead
each end keeps a hash-chained per-order ledger (``ao_events``) and the
connected action handlers exchange durable attestations / pre-commit peer
observations.  ``airorder.service.reconcile`` turns those anchors into
``play_first`` / ``program_first`` / ``unknown``.  The evidence object returned
by ``POST /air-order`` names the original tables/keys, the ledger sequences
and the causal links that make the verdict traceable.
"""

from hashlib import sha256

from radio_runtime import Problem, beat_number, encode, identifier

REGISTRATION_FIELDS = (
    'session', 'order_id', 'play_beat', 'play_request_id', 'program_beat',
)
REVIEW_FIELDS = ('session', 'order_id')
WITNESS_FIELDS = (
    'session', 'order_id', 'registration', 'origin_side', 'home_kind',
    'home_nonce', 'nonce', 'fact', 'fact_hash', 'offline',
)

GENESIS_HASH = '0' * 64

SITE = 'site'      # 现场 (receiving / floor store), home of P
BRIDGE = 'bridge'  # 桥端 (bridge store), home of C

PLAY = 'play'
PROGRAM = 'program'

HOME_NONCE = {SITE: 'home:site:play', BRIDGE: 'home:bridge:program'}
ATTEST_NONCE = {SITE: 'attest:site:play', BRIDGE: 'attest:bridge:program'}
HOME_KIND = {SITE: PLAY, BRIDGE: PROGRAM}
ORIGIN_SIDE_BY_KIND = {PLAY: SITE, PROGRAM: BRIDGE}

RELATION_PLAY_FIRST = 'play_first'
RELATION_PROGRAM_FIRST = 'program_first'
RELATION_UNKNOWN = 'unknown'


def sha256_text(text):
    return sha256(text.encode('ascii')).hexdigest()


def fact_hash(fact):
    """Hash the exact contract projection of an original action."""
    return sha256_text(encode(fact))


def play_fact(receipt):
    """The four play fields listed in the AIR_ORDER.md review response.

    Accepts either the persisted ``PlayReceipt`` dataclass or its document.
    """
    if isinstance(receipt, dict):
        return {
            'beat': receipt['beat'],
            'request_id': receipt['request_id'],
            'sequence': receipt['sequence'],
            'seal_id': receipt['seal_id'],
        }
    return {
        'beat': receipt.beat,
        'request_id': receipt.request_id,
        'sequence': receipt.sequence,
        'seal_id': receipt.seal_id,
    }


def program_fact(program):
    """The three program fields listed in the AIR_ORDER.md review response."""
    return {
        'beat': program['beat'],
        'open_id': program['open_id'],
        'seal_id': program['seal_id'],
    }


def parse_registration(args):
    if not isinstance(args, dict) or set(args) != set(REGISTRATION_FIELDS):
        raise Problem(
            400, 'invalid_fields',
            'Expected fields: ' + ', '.join(REGISTRATION_FIELDS),
        )
    session = identifier(args['session'], 'session')
    order_id = identifier(args['order_id'], 'order_id')
    play_request_id = identifier(args['play_request_id'], 'play_request_id')
    play_beat = beat_number(args['play_beat'])
    program_beat = beat_number(args['program_beat'])
    if play_beat == program_beat:
        raise Problem(400, 'invalid_registration',
                      'play_beat and program_beat must be different beats')
    return {
        'session': session,
        'order_id': order_id,
        'play_beat': play_beat,
        'play_request_id': play_request_id,
        'program_beat': program_beat,
    }


def parse_review_args(args):
    if not isinstance(args, dict) or set(args) != set(REVIEW_FIELDS):
        raise Problem(400, 'invalid_fields', 'Expected fields: session, order_id')
    return {
        'session': identifier(args['session'], 'session'),
        'order_id': identifier(args['order_id'], 'order_id'),
    }


def parse_action_args(args, names):
    """Parse /play or /seal arguments with the optional boolean ``offline``.

    The original field set stays exact; ``offline`` is the only allowed extra
    and must be a JSON boolean (never 0/1/string).
    """
    if not isinstance(args, dict):
        raise Problem(400, 'invalid_json', 'Expected a JSON object')
    required = set(names)
    if set(args) not in (required, required | {'offline'}):
        raise Problem(400, 'invalid_fields',
                      'Expected fields: ' + ', '.join(names) + ' and optional offline')
    values = {name: args[name] for name in names}
    offline = args.get('offline', False)
    if type(offline) is not bool:
        raise Problem(400, 'invalid_offline', 'offline must be a boolean')
    return values, offline


def parse_witness(args):
    if not isinstance(args, dict) or set(args) != set(WITNESS_FIELDS):
        raise Problem(400, 'invalid_fields', 'Malformed air-order witness payload')
    registration = parse_registration(args['registration'])
    session = identifier(args['session'], 'session')
    order_id = identifier(args['order_id'], 'order_id')
    if session != registration['session'] or order_id != registration['order_id']:
        raise Problem(400, 'invalid_witness', 'Witness identity disagrees with registration')
    origin_side = identifier(args['origin_side'], 'origin_side')
    home_kind = identifier(args['home_kind'], 'home_kind')
    home_nonce = identifier(args['home_nonce'], 'home_nonce')
    nonce = identifier(args['nonce'], 'nonce')
    if origin_side not in (SITE, BRIDGE) or home_kind not in (PLAY, PROGRAM):
        raise Problem(400, 'invalid_witness', 'Unknown witness side or action kind')
    if ORIGIN_SIDE_BY_KIND[home_kind] != origin_side:
        raise Problem(400, 'invalid_witness', 'Witness side does not match the action kind')
    if home_nonce != HOME_NONCE[origin_side] or nonce != ATTEST_NONCE[origin_side]:
        raise Problem(400, 'invalid_witness', 'Unexpected witness nonce')
    if type(args['offline']) is not bool:
        raise Problem(400, 'invalid_offline', 'offline must be a boolean')
    fact = args['fact']
    if origin_side == SITE:
        if not isinstance(fact, dict) or set(fact) != {'beat', 'request_id', 'sequence', 'seal_id'}:
            raise Problem(400, 'invalid_witness', 'Play fact must carry beat, request_id, sequence, seal_id')
        beat_number(fact['beat'])
        beat_number(fact['sequence'])
        identifier(fact['request_id'], 'request_id')
        identifier(fact['seal_id'], 'seal_id')
    else:
        if not isinstance(fact, dict) or set(fact) != {'beat', 'open_id', 'seal_id'}:
            raise Problem(400, 'invalid_witness', 'Program fact must carry beat, open_id, seal_id')
        beat_number(fact['beat'])
        identifier(fact['open_id'], 'open_id')
        identifier(fact['seal_id'], 'seal_id')
    if not isinstance(args['fact_hash'], str) or args['fact_hash'] != fact_hash(fact):
        raise Problem(400, 'invalid_witness', 'Witness fact hash does not match its fact')
    return {
        'session': session,
        'order_id': order_id,
        'registration': registration,
        'origin_side': origin_side,
        'home_kind': home_kind,
        'home_nonce': home_nonce,
        'nonce': nonce,
        'fact': fact,
        'fact_hash': args['fact_hash'],
        'offline': args['offline'],
    }


def event_chain_hash(order_id, seq, origin, side, kind, nonce, fact_hash,
                     payload_text, observed_seq, prev_hash):
    payload_hash = sha256_text(payload_text)
    material = encode([
        order_id, seq, origin, side, kind, nonce, fact_hash, payload_hash,
        observed_seq if observed_seq is not None else -1, prev_hash,
    ])
    return sha256_text(material)
