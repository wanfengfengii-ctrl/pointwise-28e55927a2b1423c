"""Air-order (联查) feature package.

Public HTTP surface (mounted by the two services)::

    POST /air-order/register   # on BOTH bridge and field; same JSON both ends
    POST /air-order/witness    # server-to-server attestation intake (both)
    GET  /air-order/evidence   # bridge evidence for the field review
    POST /air-order            # field: gather, verify and sign (persists)
    GET  /air-order            # field: read signed result or 202 progress

The ordering verdict never uses cross-host clocks.  It is built from the
hash-chained per-order ledgers in ``airorder.ledger`` and the causal anchors
exchanged by the connected /play and /seal handlers (see ``airorder.service``
and ``airorder.contract``).  The ``evidence`` object returned by a definite
verdict carries the two original 执 locations, the ledger event sequences,
hash chains and the specific causal proof paths.
"""
