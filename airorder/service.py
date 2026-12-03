"""Air-order use cases mounted by the bridge and receiving HTTP services.

Ordering model (no synchronized clocks):

* Each end records its designated original action as a ``home`` event in a
  per-order hash-chained SQLite ledger, atomically with the original insert.
  The home event stores ``observed_seq`` -- the ledger head visible inside the
  original commit transaction -- which can already contain the peer's
  attestation delivered by the other action handler.
* In connected mode the P handler first pulls the bridge evidence (a
  pre-commit peer observation anchor) and, after P commits, pushes a
  ``peer`` attestation to the bridge.  The C handler likewise pushes a
  program attestation to the site when the bridge was started with ``--site``.
* Explicit ``offline: true`` skips every cross-end exchange; a partitioned
  pair therefore has no causal anchor and is signed ``unknown`` even after
  connectivity returns.
* ``POST /air-order`` gathers both ledgers and originals, verifies the chains
  and the registration binding, and signs exactly one result which is
  persisted.  Later reads/replays return that same document; late messages
  never rewrite it.
"""

import json

from airorder.contract import (
    ATTEST_NONCE,
    BRIDGE,
    GENESIS_HASH,
    HOME_NONCE,
    PLAY,
    PROGRAM,
    RELATION_PLAY_FIRST,
    RELATION_PROGRAM_FIRST,
    RELATION_UNKNOWN,
    SITE,
    fact_hash,
    parse_review_args,
    parse_registration,
    parse_witness,
    play_fact,
    program_fact,
)
from airorder.ledger import (
    AirContext,
    find_play_registration,
    find_program_registration,
    find_session_registration,
    get_registration,
    ingest_peer_event,
    list_events,
    read_decision,
    record_delivery,
    store_decision,
    store_registration,
    verify_chain_for_order,
)
from airorder.transport import (
    PeerError,
    PeerMissing,
    PeerRejected,
    fetch_evidence,
    push_witness,
)
from bridge.seal import seal_beat
from monitor.play import play_beat
from monitor.receipts import read_receipt
from radio_runtime import Problem, opening_identity, seal_identity, transaction


# ---------------------------------------------------------------- registration

def register(connection, args):
    doc = parse_registration(args)
    return store_registration(connection, doc)


# ------------------------------------------------------------- peer witness API

def witness(connection, args):
    witness_doc = parse_witness(args)
    with transaction(connection):
        local_reg = get_registration(connection, witness_doc['session'], witness_doc['order_id'])
        if local_reg is not None and local_reg != witness_doc['registration']:
            raise Problem(
                409, 'air_order_mismatch',
                'The two ends bound the same air-order number to different parameters',
            )
        event, created = ingest_peer_event(connection, witness_doc)
    return {
        'received': True,
        'session': witness_doc['session'],
        'order_id': witness_doc['order_id'],
        'seq': event['seq'],
        'chain_hash': event['chain_hash'],
        'duplicate': not created,
    }


def evidence_document(connection, session, order_id):
    """Bridge-side evidence read by the field review (and operators)."""
    reg = get_registration(connection, session, order_id)
    if reg is None:
        raise Problem(404, 'unknown_air_order',
                       'No air-order registration for this order at the bridge')
    program = None
    row = connection.execute(
        'SELECT snapshot FROM program_beats WHERE session = ? AND beat = ?',
        (session, reg['program_beat']),
    ).fetchone()
    if row is not None:
        program = json.loads(row['snapshot'])
    return {
        'session': session,
        'order_id': order_id,
        'registration': reg,
        'program': program,
        'events': list_events(connection, order_id),
    }


# ------------------------------------------------- original action integration

def _play_preview(bridge_url, reg):
    """Fetch the bridge ledger state BEFORE P's commit (best effort)."""
    try:
        doc = fetch_evidence(bridge_url, reg['session'], reg['order_id'])
    except PeerMissing:
        return {'fetched': False, 'error': 'peer_registration_missing'}
    except PeerError as exc:
        return {'fetched': False, 'error': 'peer_unavailable', 'detail': str(exc)}
    events = doc.get('events') or []
    head = events[-1] if events else None
    program_home = next(
        (event for event in events
         if event.get('origin') == 'home' and event.get('kind') == PROGRAM),
        None,
    )
    return {
        'fetched': True,
        'bridge_head_seq': head['seq'] if head else 0,
        'bridge_head_chain_hash': head['chain_hash'] if head else GENESIS_HASH,
        'program_home': None if program_home is None else {
            'seq': program_home['seq'],
            'chain_hash': program_home['chain_hash'],
            'fact_hash': program_home['fact_hash'],
        },
    }


def _deliver_play_attest(connection, bridge_url, reg, receipt):
    fact = play_fact(receipt)
    body = {
        'session': reg['session'],
        'order_id': reg['order_id'],
        'registration': reg,
        'origin_side': SITE,
        'home_kind': PLAY,
        'home_nonce': HOME_NONCE[SITE],
        'nonce': ATTEST_NONCE[SITE],
        'fact': fact,
        'fact_hash': fact_hash(fact),
        'offline': False,
    }
    try:
        ack = push_witness(bridge_url, body)
    except PeerRejected as exc:
        record_delivery(connection, reg['order_id'], body['nonce'], BRIDGE,
                        'conflict', detail=str(exc))
        raise Problem(409, 'air_order_mismatch',
                       'The bridge verified a different binding for this air-order',
                       peer_status=exc.status, peer_body=exc.body) from exc
    except PeerError as exc:
        record_delivery(connection, reg['order_id'], body['nonce'], BRIDGE,
                        'unavailable', detail=str(exc))
        return
    record_delivery(connection, reg['order_id'], body['nonce'], BRIDGE,
                    'duplicate' if ack.get('duplicate') else 'delivered',
                    peer_seq=ack.get('seq'))


def play_action(connection, bridge_url, session, beat, request_id, offline):
    from airorder.ledger import find_play_registration, find_session_registration

    reg = find_play_registration(connection, session, beat, request_id)
    if reg is None:
        # The registered request number paired with the wrong beat is a 409
        # even before the local copy/ receipt lookup.  Other request ids and
        # other beats remain ordinary plays.
        session_reg = find_session_registration(connection, session)
        if (session_reg is not None and request_id == session_reg['play_request_id']
                and beat != session_reg['play_beat']):
            raise Problem(409, 'play_conflict',
                          'The registered play request is bound to a different beat')
        return play_beat(connection, session, beat, request_id)

    preview = None if offline else _play_preview(bridge_url, reg)
    air = AirContext(order_id=reg['order_id'], registration=reg,
                     offline=offline, peer_preview=preview)
    receipt = play_beat(connection, session, beat, request_id, air=air)
    if not offline:
        _deliver_play_attest(connection, bridge_url, reg, receipt)
    return receipt


def _deliver_program_attest(connection, site_url, reg, program):
    fact = program_fact(program)
    body = {
        'session': reg['session'],
        'order_id': reg['order_id'],
        'registration': reg,
        'origin_side': BRIDGE,
        'home_kind': PROGRAM,
        'home_nonce': HOME_NONCE[BRIDGE],
        'nonce': ATTEST_NONCE[BRIDGE],
        'fact': fact,
        'fact_hash': fact_hash(fact),
        'offline': False,
    }
    try:
        ack = push_witness(site_url, body)
    except PeerRejected as exc:
        record_delivery(connection, reg['order_id'], body['nonce'], SITE,
                        'conflict', detail=str(exc))
        raise Problem(409, 'air_order_mismatch',
                       'The field station verified a different binding for this air-order',
                       peer_status=exc.status, peer_body=exc.body) from exc
    except PeerError as exc:
        record_delivery(connection, reg['order_id'], body['nonce'], SITE,
                        'unavailable', detail=str(exc))
        return
    record_delivery(connection, reg['order_id'], body['nonce'], SITE,
                    'duplicate' if ack.get('duplicate') else 'delivered',
                    peer_seq=ack.get('seq'))


def seal_action(connection, site_url, session, beat, offline):
    from airorder.ledger import find_program_registration

    reg = find_program_registration(connection, session, beat)
    if reg is None:
        return seal_beat(connection, session, beat)
    air = AirContext(order_id=reg['order_id'], registration=reg, offline=offline)
    result = seal_beat(connection, session, beat, air=air)
    if not offline and site_url:
        _deliver_program_attest(connection, site_url, reg, result['program'])
    return result


# ------------------------------------------------------------- review / signing

def _event_ref(event):
    if event is None:
        return None
    return {
        'seq': event['seq'],
        'origin': event['origin'],
        'side': event['side'],
        'kind': event['kind'],
        'nonce': event['nonce'],
        'chain_hash': event['chain_hash'],
    }


def _find_event(events, **criteria):
    for event in events:
        if all(event.get(key) == value for key, value in criteria.items()):
            return event
    return None


def _build_evidence(reg, play_out, program_out, site_events, bridge_events, proofs):
    direction = proofs[0]['path']
    return {
        'order_id': reg['order_id'],
        'session': reg['session'],
        'method': 'independent_sqlite_ledgers_with_hash_chains_and_causal_anchors',
        'clock_policy': 'No cross-host clock or timestamp is used for ordering',
        'determination_basis': direction,
        'proofs': proofs,
        'originals': {
            'play': {
                'service': 'receiving', 'endpoint': 'POST /play',
                'table': 'play_receipts',
                'lookup': {'session': reg['session'], 'request_id': reg['play_request_id']},
                'document': play_out,
            },
            'program': {
                'service': 'bridge', 'endpoint': 'POST /seal',
                'table': 'sealed_beats',
                'lookup': {'session': reg['session'], 'beat': reg['program_beat']},
                'document': program_out,
            },
        },
        'ledgers': {
            'site': {'role': 'field', 'events': site_events},
            'bridge': {'role': 'bridge', 'events': bridge_events},
        },
        'readable_verification_fields': [
            'ledgers.<end>.events[].seq is the per-order monotonic local sequence',
            'events[].prev_hash and events[].chain_hash are recomputable from '
            'airorder.contract.event_chain_hash over the event fields and canonical payload',
            'events[].fact_hash equals sha256 of the exact play/program response projection',
            'home events record observed_seq = ledger head inside the original commit transaction',
            'proofs[].path names the causal link and the referenced event sequences',
        ],
    }


def reconcile(reg, play_out, program_out, site_events, bridge_events):
    """Return (relation, evidence_or_None, proofs)."""
    play_hash = fact_hash(play_out)
    program_hash = fact_hash(program_out)

    site_home_play = _find_event(
        site_events, origin='home', side=SITE, kind=PLAY, fact_hash=play_hash)
    bridge_home_program = _find_event(
        bridge_events, origin='home', side=BRIDGE, kind=PROGRAM, fact_hash=program_hash)

    play_proofs = []
    program_proofs = []

    # P-first anchor 1: P's attestation was durably on the bridge ledger before
    # C's home commit transaction recorded its observed head.
    bridge_peer_play = _find_event(
        bridge_events, origin='peer', side=SITE, kind=PLAY, fact_hash=play_hash)
    if (bridge_peer_play is not None and bridge_home_program is not None
            and site_home_play is not None
            and bridge_home_program.get('observed_seq') is not None
            and bridge_home_program['observed_seq'] >= bridge_peer_play['seq']):
        play_proofs.append({
            'path': 'play_attest_observed_by_program_commit',
            'play_home_event': _event_ref(site_home_play),
            'play_attest_event': _event_ref(bridge_peer_play),
            'program_home_event': _event_ref(bridge_home_program),
            'order_link': (
                f"P commit ({site_home_play['nonce']}) -> bridge attest seq "
                f"{bridge_peer_play['seq']} -> C commit ({bridge_home_program['nonce']}) "
                f"observed bridge head seq {bridge_home_program['observed_seq']}"
            ),
        })

    # C-first anchor 1: C's attestation reached the site ledger and was
    # observed by P's home commit transaction (bridge started with --site).
    site_peer_program = _find_event(
        site_events, origin='peer', side=BRIDGE, kind=PROGRAM, fact_hash=program_hash)
    if (site_peer_program is not None and site_home_play is not None
            and bridge_home_program is not None
            and site_home_play.get('observed_seq') is not None
            and site_home_play['observed_seq'] >= site_peer_program['seq']):
        program_proofs.append({
            'path': 'program_attest_observed_by_play_commit',
            'program_home_event': _event_ref(bridge_home_program),
            'program_attest_event': _event_ref(site_peer_program),
            'play_home_event': _event_ref(site_home_play),
            'order_link': (
                f"C commit ({bridge_home_program['nonce']}) -> site attest seq "
                f"{site_peer_program['seq']} -> P commit ({site_home_play['nonce']}) "
                f"observed site head seq {site_home_play['observed_seq']}"
            ),
        })

    # C-first anchor 2: P's pre-commit pull of the bridge ledger already
    # contained C's home event.  Works without any bridge -> site callback.
    if site_home_play is not None:
        preview = (site_home_play.get('payload') or {}).get('peer_preview') or {}
        anchor = preview.get('program_home') if preview.get('fetched') else None
        if anchor and anchor.get('fact_hash') == program_hash:
            anchored_program = _find_event(
                bridge_events, seq=anchor.get('seq'),
                origin='home', side=BRIDGE, kind=PROGRAM)
            if (anchored_program is not None
                    and anchored_program['chain_hash'] == anchor.get('chain_hash')
                    and anchored_program['fact_hash'] == program_hash):
                program_proofs.append({
                    'path': 'play_pre_commit_preview_observed_program',
                    'program_home_event': _event_ref(anchored_program),
                    'play_home_event': _event_ref(site_home_play),
                    'preview_anchor': {
                        'bridge_head_seq': preview.get('bridge_head_seq'),
                        'bridge_head_chain_hash': preview.get('bridge_head_chain_hash'),
                        'program_home': anchor,
                    },
                    'order_link': (
                        'P handler fetched /air-order/evidence before persisting P; '
                        f'the bridge ledger already held C home event seq {anchor["seq"]}'
                    ),
                })

    if play_proofs and not program_proofs:
        evidence = _build_evidence(
            reg, play_out, program_out, site_events, bridge_events, play_proofs)
        return RELATION_PLAY_FIRST, evidence, play_proofs
    if program_proofs and not play_proofs:
        evidence = _build_evidence(
            reg, play_out, program_out, site_events, bridge_events, program_proofs)
        return RELATION_PROGRAM_FIRST, evidence, program_proofs

    # No verified causal anchor in either direction -- notably two explicit
    # offline actions that exchanged no ordering basis.  Both orders remain
    # possible, so the contract requires unknown with evidence null.
    return RELATION_UNKNOWN, None, []


def assess(connection, bridge_url, session, order_id):
    """Gather and verify everything; return ``(review_document, progress)``.

    Read-only with respect to the local decision table.  Raises Problem(202)
    when originals or evidence are still missing/unreachable and Problem(409)
    on a verified cross-end binding mismatch.
    """
    reg = get_registration(connection, session, order_id)
    if reg is None:
        raise Problem(404, 'unknown_air_order',
                      'No air-order registration for this order at the field station')
    progress = {
        'site_registration': True,
        'bridge_registration': False,
        'play_ready': False,
        'program_ready': False,
        'evidence_chains_verified': False,
        'order_basis': 'undetermined',
    }
    try:
        bridge_doc = fetch_evidence(bridge_url, session, order_id)
    except PeerMissing as exc:
        raise Problem(202, 'air_order_pending',
                      'The bridge has not registered this air-order yet',
                      reason='bridge_registration_missing', progress=progress) from exc
    except PeerError as exc:
        raise Problem(202, 'air_order_pending',
                      'Bridge evidence is temporarily unavailable',
                      reason='bridge_unavailable', progress=progress) from exc

    progress['bridge_registration'] = True
    bridge_reg = bridge_doc.get('registration')
    if not isinstance(bridge_reg, dict) or bridge_reg != reg:
        raise Problem(409, 'air_order_mismatch',
                      'The two ends bound the same air-order number to different parameters',
                      site_registration=reg, bridge_registration=bridge_reg)

    receipt = read_receipt(connection, session, reg['play_request_id'])
    if receipt is None or receipt.beat != reg['play_beat']:
        raise Problem(202, 'air_order_pending',
                      'The designated play original has not been persisted yet',
                      reason='missing_play', progress=progress)
    progress['play_ready'] = True
    play_out = play_fact(receipt)

    program = bridge_doc.get('program')
    if not isinstance(program, dict) or program.get('beat') != reg['program_beat']:
        raise Problem(202, 'air_order_pending',
                      'The designated program seal has not been published at the bridge yet',
                      reason='missing_program', progress=progress)
    sources = program.get('sources') if isinstance(program.get('sources'), dict) else {}
    if (program.get('open_id') != opening_identity(session, sources)
            or program.get('seal_id') != seal_identity(program['open_id'], program['beat'])):
        raise Problem(202, 'air_order_pending',
                      'Bridge program provenance cannot be verified',
                      reason='program_provenance', progress=progress)
    progress['program_ready'] = True
    program_out = program_fact(program)

    site_events = list_events(connection, order_id)
    bridge_events = bridge_doc.get('events') or []
    if (not verify_chain_for_order(order_id, site_events)
            or not verify_chain_for_order(order_id, bridge_events)):
        raise Problem(202, 'air_order_pending',
                      'The ordering ledger chain cannot be verified yet',
                      reason='ledger_chain', progress=progress)
    progress['evidence_chains_verified'] = True

    relation, evidence, _proofs = reconcile(
        reg, play_out, program_out, site_events, bridge_events)
    progress['order_basis'] = relation if relation != RELATION_UNKNOWN else 'undetermined'
    document = {
        'session': session,
        'order_id': order_id,
        'relation': relation,
        'play': play_out,
        'program': program_out,
        'evidence': evidence,
    }
    return document, progress


def submit_review(connection, bridge_url, args):
    args = parse_review_args(args)
    decision = read_decision(connection, args['session'], args['order_id'])
    if decision is not None:
        return decision
    document, _progress = assess(connection, bridge_url, args['session'], args['order_id'])
    return store_decision(connection, document)


def read_review(connection, bridge_url, args):
    """GET /air-order: return a signed result, otherwise 202 progress only."""
    args = parse_review_args(args)
    decision = read_decision(connection, args['session'], args['order_id'])
    if decision is not None:
        return decision
    _document, progress = assess(connection, bridge_url, args['session'], args['order_id'])
    raise Problem(202, 'air_order_unsigned',
                  'The air-order is complete enough to assess but not signed; '
                  'submit POST /air-order to sign the result',
                  progress=progress)
