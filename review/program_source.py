import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

from radio_runtime import Problem


def program_origin(address):
    try:
        target = urlsplit(address)
        port = target.port
    except ValueError as exc:
        raise ValueError('Bridge address must be http://127.0.0.1:<port>') from exc
    if (target.scheme != 'http' or port is None or port == 0 or
            target.netloc != f'127.0.0.1:{port}' or target.path not in ('', '/') or
            target.query or target.fragment):
        raise ValueError('Bridge address must be http://127.0.0.1:<port>')
    return f'http://127.0.0.1:{port}'


def fetch_program_range(bridge_url, session, first, last):
    query = urlencode({'session': session, 'first': first, 'last': last})
    url = f'{program_origin(bridge_url)}/program?{query}'
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(url, timeout=3) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            body = json.load(exc)
        except (ValueError, HTTPException, OSError):
            body = None
        finally:
            exc.close()
        if exc.code == 404 and isinstance(body, dict) and body.get('error') == 'missing_program':
            raise Problem(404, 'missing_program', 'The bridge does not have the complete formal range') from exc
        raise Problem(502, 'invalid_program', 'The bridge rejected the program query') from exc
    except (URLError, HTTPException, OSError) as exc:
        raise Problem(503, 'bridge_unavailable', 'Cannot read formal program from the bridge') from exc
    except ValueError as exc:
        raise Problem(502, 'invalid_program', 'The bridge returned an unreadable program') from exc
