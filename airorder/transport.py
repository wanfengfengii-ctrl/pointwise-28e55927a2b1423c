"""Loopback HTTP transport for air-order handoff between the two stores.

The site always knows the bridge URL (``--bridge``).  The bridge may optionally
know the site URL (``--site``) for symmetric attestation push; the review path
only requires site -> bridge reads and the P -> bridge attestation push.

All calls use an explicit no-proxy opener and short timeouts so that a
partitioned peer can never block or change the local original action.
"""

import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from review.program_source import program_origin

_TIMEOUT = 3.0


class PeerError(Exception):
    """The peer could not be contacted or returned an unreadable reply."""


class PeerUnavailable(PeerError):
    """Connection refused / timeout / transport failure."""


class PeerMissing(PeerError):
    """The peer answered 404 for the order evidence."""


class PeerRejected(PeerError):
    """The peer answered a non-404 error (notably 409 identity mismatch)."""

    def __init__(self, status, body):
        super().__init__(f'peer rejected with {status}')
        self.status = status
        self.body = body if isinstance(body, dict) else {}


_opener = build_opener(ProxyHandler({}))


def _request(method, url, body=None, timeout=_TIMEOUT):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=True, sort_keys=True,
                          separators=(',', ':')).encode('ascii')
        headers['Content-Type'] = 'application/json'
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with _opener.open(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        try:
            raw = json.load(exc)
        except (ValueError, HTTPException, OSError):
            raw = None
        finally:
            exc.close()
        if exc.code == 404:
            raise PeerMissing(raw) from exc
        raise PeerRejected(exc.code, raw) from exc
    except (URLError, HTTPException, OSError) as exc:
        raise PeerUnavailable(str(exc)) from exc
    except ValueError as exc:
        raise PeerError('The peer returned an unreadable JSON document') from exc


def evidence_url(bridge_url, session, order_id):
    query = urlencode({'session': session, 'order_id': order_id})
    return f'{program_origin(bridge_url)}/air-order/evidence?{query}'


def fetch_evidence(bridge_url, session, order_id):
    """Return the bridge evidence document for one order."""
    _, document = _request('GET', evidence_url(bridge_url, session, order_id))
    return document


def push_witness(peer_url, witness):
    """Push a home-action attestation to the peer's /air-order/witness."""
    base = program_origin(peer_url)
    _, document = _request('POST', f'{base}/air-order/witness', body=witness)
    return document
