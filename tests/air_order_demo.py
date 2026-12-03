"""Runnable demo for the delivered air-order cross-check.

Runs the exact AIR_ORDER.md ``shift`` exercise against two loopback services
started from the real entry points:

1. connected P-before-C with the P success reply held back (reply inversion)
   -> signed ``play_first``;
2. connected C-before-P on another opening -> signed ``program_first``;
3. two partitioned shows with explicit ``offline`` handling (one P-first,
   one C-first) -> both signed ``unknown`` after reconnect.

Every signed document and the two original 执 (play receipt and sealed program)
are included in the final ``POINTWISE_SCENARIO`` line.  Any failed assertion
raises and the process exits non-zero.
"""

import json

from tests.air_order_example import CUE, PLAY, inverted_replies, prepare
from tests.support import live_radio, ok
from tests.test_air_order import REG, register_both, review_get, review_post


def _signed(radio):
    status, body = review_post(radio)
    if status != 200:
        raise AssertionError(f'air-order review failed: {status} {body}')
    return body


def run_demo():
    scenarios = []

    # 1. Connected: P actually commits first; its 200 reply is held while C's
    #    seal is called and the seal reply returns first.
    with live_radio('shift') as radio:
        register_both(radio)
        prepare(radio)
        play, seal = inverted_replies(radio)
        signed = _signed(radio)
        if signed['relation'] != 'play_first':
            raise AssertionError(f'expected play_first, got {signed["relation"]}')
        if review_get(radio)[1] != signed:
            raise AssertionError('GET did not read back the signed result')
        scenarios.append({
            'case_id': 'air-order.demo.play-first-reply-inversion',
            'actual_first_submission': ['play', 'seal'],
            'reply_order_observed_by_caller': ['seal', 'play'],
            'signed': signed,
            'play_original': play,
            'program_original': seal['program'],
        })

    # 2. Another opening: C is sealed first, then P is played while connected.
    with live_radio('shift') as radio:
        register_both(radio)
        prepare(radio)
        seal = ok(radio.bridge('/seal', **CUE))
        play = ok(radio.site('/play', **PLAY))
        signed = _signed(radio)
        if signed['relation'] != 'program_first':
            raise AssertionError(f'expected program_first, got {signed["relation"]}')
        if (play['sound'], play['sequence'], seal['program']['sound']) != ([5], 1, [12]):
            raise AssertionError('demo audio facts drifted')
        scenarios.append({
            'case_id': 'air-order.demo.program-first-connected',
            'actual_first_submission': ['seal', 'play'],
            'signed': signed,
            'play_original': play,
            'program_original': seal['program'],
        })

    # 3. Two partitioned shows: no ordering basis exchanged; both ends explicitly
    #    choose offline.  After reconnect both are signed unknown.
    offline_results = []
    for play_first in (True, False):
        with live_radio('shift') as radio:
            register_both(radio)
            prepare(radio)
            if play_first:
                radio.stop_bridge()
                play = ok(radio.site('/play', beat=1, request_id='listen', offline=True))
                radio.stop_site()
                radio.start_bridge()
                seal = ok(radio.bridge('/seal', beat=2, offline=True))
                radio.start_site()
            else:
                radio.stop_site()
                seal = ok(radio.bridge('/seal', beat=2, offline=True))
                radio.stop_bridge()
                radio.start_site()
                play = ok(radio.site('/play', beat=1, request_id='listen', offline=True))
                radio.start_bridge()
            signed = _signed(radio)
            if signed['relation'] != 'unknown' or signed['evidence'] is not None:
                raise AssertionError(f'expected unknown with null evidence, got {signed}')
            offline_results.append({
                'case_id': 'air-order.demo.offline-' + ('play-first' if play_first else 'program-first'),
                'local_first_submission': ['play', 'seal'] if play_first else ['seal', 'play'],
                'signed': signed,
                'play_original': play,
                'program_original': seal['program'],
            })
    scenarios.extend(offline_results)

    return {
        'case_id': 'air-order.demo',
        'registration': {'session': 'shift', **REG},
        'verdict_summary': [
            {'case': item['case_id'], 'relation': item['signed']['relation']}
            for item in scenarios
        ],
        'scenarios': scenarios,
    }


if __name__ == '__main__':
    print('POINTWISE_SCENARIO ' + json.dumps(run_demo(), ensure_ascii=False, sort_keys=True))
