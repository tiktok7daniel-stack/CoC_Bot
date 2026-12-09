"""Access tiers (docs/ACCESS-TIERS.md, "App"): the player's chosen region, region pings, queue estimates, Supporter pass.

The chosen region is kept in this user's app data (region.json beside the saved activation), so the desktop backend and
the autoplay subprocess read the same choice:
- free turns send it as "region" (AccessClient.free_turn); before anything is chosen the edge region is the fallback;
- edge requests send "fly-prefer-region: <chosen>" for fra/gru/sin (RemotePolicy); "na" (North America West) uses no
  edge, only the key server;
- "iad" (North America East) is a desktop choice: it plays in the key server's North America line (free turns and
  estimates send "na", since the key server knows no "iad" region) and its inference uses only the Ashburn edge
  (NA_EAST_URL, health region "iad") when the key server hands this player an edge token, else the key server.

Everything the server adds for tiers is optional here: an old server answers 404 to /v1/free/estimate and
/v1/supporter/checkout, and the caller hides that part.
"""
import http.client
import json
import os
import ssl
import statistics
import sys
import threading
import time
from urllib.parse import quote, urlsplit
from .access_client import EDGE_REGIONS, CLIENT_USER_AGENT, AccessError, _open_http_connection, network_error_detail, network_error_kind
from .platform_os import app_data_dir

NA = 'na'                         # North America West: the key server itself
NA_EAST = 'iad'                   # North America East: the Ashburn edge, queued in the key server's na line
NA_REGIONS = (NA, NA_EAST)
REGIONS = (NA, NA_EAST, *EDGE_REGIONS)
# The Ashburn edge's own address (its /health answers region "iad"); also one of the urls the key server advertises.
NA_EAST_URL = 'https://na-east.royalemind.com'
# The Fly edge app every region answers on; a /v1/model answer's edge url replaces it when one is known.
DEFAULT_EDGE_URL = 'https://royalemind-edge.fly.dev'
PROBES = 3
PING_TIMEOUT_SECONDS = 3.0
WAKE_TIMEOUT_SECONDS = 8.0        # the first request may wake a stopped Fly machine; it is not counted
HIGH_PING_MS = 150
ESTIMATE_TIMEOUT_SECONDS = 5.0

_lock = threading.Lock()
_cache = {'mtime': None, 'region': None}


def region_path():
    return app_data_dir() / 'access' / 'region.json'


def clean_region(value):
    value = str(value or '').strip().lower()
    return value if value in REGIONS else None


def queue_region(region):
    """The region the key server is told about for free turns and queue estimates: North America East (iad) waits in
    the same North America line as West (the key server has no "iad" region: it would answer 400 to an estimate and
    put a free turn in the player's country's region). Everything else is sent as it is; None stays None."""
    return NA if region == NA_EAST else region


def chosen_region():
    """The region the player picked (na, iad, fra, gru, sin, syd or jnb), or None when nothing is chosen. Never raises.
    Re-read only when the file changes, so it is cheap on every request."""
    path = region_path()
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        with _lock:
            _cache.update(mtime=None, region=None)
        return None
    with _lock:
        if _cache['mtime'] == mtime:
            return _cache['region']
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        region = clean_region(data.get('region')) if isinstance(data, dict) else None
    except (OSError, ValueError):
        region = None
    with _lock:
        _cache.update(mtime=mtime, region=region)
    return region


def save_region(region):
    """Save the player's choice; None clears it. Raises ValueError for anything not in REGIONS."""
    path = region_path()
    if region is None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    else:
        value = clean_region(region)
        if value is None:
            raise ValueError('Choose a region from the server list.')
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
        try:
            temporary.write_text(json.dumps(dict(region=value, chosen_at=time.time())), encoding='utf-8')
            os.replace(temporary, path)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
    with _lock:
        _cache.update(mtime=None, region=None)
    return chosen_region()


def tiers_server_path():
    return app_data_dir() / 'access' / 'tiers-server.json'


def note_tiers_server(service_url, supported):
    """The desktop backend records whether this key server has access tiers (GET /v1/free/estimate?region=na answered
    200). Never raises."""
    path = tiers_server_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
        temporary.write_text(json.dumps(dict(service_url=str(service_url).rstrip('/'), supported=bool(supported),
                                             at=time.time())), encoding='utf-8')
        os.replace(temporary, path)
    except OSError:
        pass


def tiers_supported(service_url):
    """True only when the backend found access tiers on this same key server. Missing, unreadable or another server:
    False, so the app behaves exactly as 0.5.129 (edge chosen by speed, queue v2's edge region)."""
    try:
        data = json.loads(tiers_server_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    return (isinstance(data, dict) and data.get('supported') is True and isinstance(service_url, str)
            and data.get('service_url') == service_url.rstrip('/'))


def effective_region(service_url):
    """The chosen region, but only against a key server with access tiers; else None (0.5.129 behaviour)."""
    return chosen_region() if tiers_supported(service_url) else None


def chosen_edge_region():
    """The chosen Fly region (fra, gru, sin, syd or jnb) for fly-prefer-region, or None (nothing chosen, na or iad)."""
    region = chosen_region()
    return region if region in EDGE_REGIONS else None


# ------------------------------------------------------------------ pings

class HealthStatusError(OSError):
    """/health answered with a status other than 200 (kept apart so the reason can name the status)."""
    def __init__(self, status):
        super().__init__(f'health status {status}')
        self.status = status


def _get(conn, path, headers, timeout):
    conn.timeout = timeout
    if getattr(conn, 'sock', None) is not None:
        conn.sock.settimeout(timeout)
    started = time.perf_counter()
    conn.request('GET', path, headers=headers)
    response = conn.getresponse()
    raw = response.read(65537)
    elapsed = (time.perf_counter() - started) * 1000.0
    if response.will_close:
        conn.close()
    if response.status != 200:
        raise HealthStatusError(response.status)
    if len(raw) > 65536:
        raise ValueError('health answer too long')
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('health answer is not an object')
    return elapsed, data


def ping_detail(base_url, prefer_region=None, probes=PROBES, timeout=PING_TIMEOUT_SECONDS,
                wake_timeout=WAKE_TIMEOUT_SECONDS, connection_factory=_open_http_connection):
    """Median /health time (ms) over `probes` requests on one keep-alive connection (no extra wake request: the first,
    which connects and may wake a machine, gets the longer timeout and the median discards it when slow).
    Returns (median_ms, last health answer, None) or (None, None, (reason code, log detail)) on a failure, the code from
    access_client.network_error_kind. Never raises. prefer_region: fly-prefer-region (Fly only)."""
    parsed = urlsplit(base_url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return None, None, ('network', 'not an http(s) url')
    path = parsed.path.rstrip('/') + '/health'
    headers = {'User-Agent': CLIENT_USER_AGENT, 'Cache-Control': 'no-cache'}
    if prefer_region:
        headers['fly-prefer-region'] = prefer_region
    conn = None
    try:
        conn = connection_factory(parsed, wake_timeout)
        times, data = [], None
        for index in range(max(1, int(probes))):
            elapsed, data = _get(conn, path, headers, wake_timeout if index == 0 else timeout)
            times.append(elapsed)
        return statistics.median(times), data, None
    except (OSError, http.client.HTTPException, ValueError, ssl.SSLError) as error:
        status = error.status if isinstance(error, HealthStatusError) else None
        cause = None if isinstance(error, HealthStatusError) else error
        return None, None, (network_error_kind(cause, status), network_error_detail(cause, status))
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def ping(base_url, prefer_region=None, probes=PROBES, timeout=PING_TIMEOUT_SECONDS, wake_timeout=WAKE_TIMEOUT_SECONDS,
         connection_factory=_open_http_connection):
    """ping_detail without the reason: (median_ms, last health answer) or (None, None). Never raises."""
    ms, data, _why = ping_detail(base_url, prefer_region, probes, timeout, wake_timeout, connection_factory)
    return ms, data


def system_proxy():
    """'yes' when this PC has a system or environment proxy set (the app connects directly and does not use it), else
    'no'; for the app log only (a browser that uses the proxy can work while the app cannot). Never raises."""
    try:
        import urllib.request
        found = urllib.request.getproxies()
        return 'yes' if any(k in found for k in ('https', 'http', 'all')) else 'no'
    except Exception:
        return 'unknown'


def _printable(value, limit=20):
    """A server-sent name for the log: printable characters only (no line breaks), at most `limit` of them."""
    return ''.join(c for c in str(value or '') if c.isprintable())[:limit]


def _log_ping_failure(region, url, reason, detail):
    """One line in the app log (the backend's stderr goes to runtime/desktop.log), written in one call so lines from
    regions failing at once never merge. Never raises."""
    try:
        host = urlsplit(url).hostname or '?'
        line = (f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] region ping {region} via {host} failed: {reason}: '
                f'{_printable(detail, 400)}; system proxy set: {system_proxy()}\n')
        sys.stderr.write(line)
        sys.stderr.flush()
    except Exception:
        pass


def ping_region(region, service_url, edge_url=None, ping_fn=ping_detail, log=True):
    """{'region', 'pingMs', 'available', 'highPing', 'reason'} for one region. North America West (na) is the key
    server's own /health; North America East (iad) is the Ashburn edge's own /health (NA_EAST_URL, no header); a Fly
    region is the edge /health with fly-prefer-region. An edge that answers from another region makes that region
    unavailable. reason is None when available, else a network_error_kind code or 'other_region' (the window shows a
    short reason; the full cause goes to the app log). ping_fn may return (ms, data) or (ms, data, why)."""
    if region == NA:
        url = service_url
        answer = ping_fn(url)
    elif region == NA_EAST:
        url = NA_EAST_URL
        answer = ping_fn(url)
    else:
        url = edge_url or DEFAULT_EDGE_URL
        answer = ping_fn(url, prefer_region=region)
    ms, data = answer[0], answer[1]
    why = answer[2] if len(answer) > 2 else None
    if region == NA:
        answered = NA if data is not None else None
    else:
        answered = str(data.get('region') or '').strip().lower() if isinstance(data, dict) else None
    available = ms is not None and answered == region
    value = round(ms) if available else None
    reason = None
    if not available:
        if ms is not None and data is not None:
            reason, detail = 'other_region', f'asked for {region}, the server answered from {_printable(answered) or "an unnamed region"}'
        else:
            reason, detail = why if why else ('network', 'no answer')
        if log:
            _log_ping_failure(region, url, reason, detail)
    return dict(region=region, pingMs=value, available=available, highPing=bool(value is not None and value > HIGH_PING_MS),
                reason=reason)


# ------------------------------------------------------------------ estimates

def estimate(client, region):
    """GET /v1/free/estimate?region=... (no login; iad asks for na, the line it waits in). Returns the answer's known
    fields, or raises AccessError ('not_found' on an older server that has no such route)."""
    result = client.request('GET', '/v1/free/estimate?region=' + quote(queue_region(region)), authenticated=False)
    if not isinstance(result, dict):
        raise AccessError('Unexpected estimate answer.', 'unknown')
    wait = result.get('est_wait_seconds')
    wait = int(wait) if isinstance(wait, (int, float)) and not isinstance(wait, bool) and wait >= 0 else None
    def count(key):
        value = result.get(key)
        return int(value) if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    return dict(waitSeconds=wait, playing=count('playing'), places=count('places'), waiting=count('waiting'))


def wait_minutes(seconds):
    """'about N min' rounding for a known wait (at least 1)."""
    return max(1, int(round(seconds / 60.0)))


# ------------------------------------------------------------------ links the app opens

# The only hosts the app opens in the browser for access tiers (the Stripe Checkout page, the site, the Discord invite).
OPEN_HOSTS = ('checkout.stripe.com', 'royalemind.com', 'www.royalemind.com', 'discord.gg', 'discord.com')
BAD_URL_CHARS = frozenset('"\'`<>\\')


def allowed_url(url):
    """True for an https URL on OPEN_HOSTS (default port, no user info) with no whitespace, control characters, quotes
    or backslashes; anything else is never opened."""
    if not isinstance(url, str) or not 0 < len(url) <= 4096:
        return False
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c in BAD_URL_CHARS for c in url):
        return False
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return (parsed.scheme == 'https' and parsed.hostname in OPEN_HOSTS and port in (None, 443)
            and parsed.username is None and parsed.password is None)


# ------------------------------------------------------------------ Discord link code

def link_code(client):
    """POST /v1/link/code (session token + device header): a short code the player types in Discord as /link CODE.
    Returns {'code', 'expiresIn'} (seconds). Raises AccessError ('not_found' on an older server: the button is hidden)."""
    result = client.request('POST', '/v1/link/code', {})
    code = result.get('code') if isinstance(result, dict) else None
    if not isinstance(code, str) or not 4 <= len(code) <= 16 or not code.isascii() or not code.isalnum():
        raise AccessError('The Discord link code could not be read. Try again.', 'unknown')
    expires = result.get('expires_in')
    expires = int(expires) if isinstance(expires, (int, float)) and not isinstance(expires, bool) and 0 < expires <= 86400 else 600
    return dict(code=code.upper(), expiresIn=expires)


# ------------------------------------------------------------------ Supporter pass

def supporter_info(client):
    """GET /v1/supporter (no login): {'available', 'text', 'minCents', 'days', 'discordUrl'}; odd fields become None.
    Raises AccessError ('not_found' on an older server: the card is hidden)."""
    result = client.request('GET', '/v1/supporter', authenticated=False)
    if not isinstance(result, dict):
        raise AccessError('Unexpected Supporter answer.', 'unknown')
    def whole(key):
        value = result.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    text = result.get('text')
    text = (' '.join(text.split())[:200] or None) if isinstance(text, str) else None
    url = result.get('discord_url')
    discord = url if allowed_url(url) else None
    return dict(available=result.get('available') is True, text=text, minCents=whole('min_cents'), days=whole('days'),
                discordUrl=discord)


def supporter_checkout(client):
    """POST /v1/supporter/checkout (session token + device header); returns the https Checkout URL. Raises AccessError:
    'not_found' (older server), status 401, 409 'supporter_not_needed', 429, 503 'supporter_off'/'supporter_unavailable'."""
    result = client.request('POST', '/v1/supporter/checkout', {})
    url = result.get('url') if isinstance(result, dict) else None
    if not allowed_url(url):
        raise AccessError('The Supporter pass page could not be opened. Try again later.', 'unknown')
    return url


# ------------------------------------------------------------------ Streamer Mode (docs/STREAMER-MODE.md)

def _streamer(result):
    if not isinstance(result, dict) or not isinstance(result.get('missing', []), list):
        raise AccessError('Streamer Mode could not be read. Try again.', 'unknown')
    return result


def streamer_status(client):
    """GET /v1/streamer: the player's Streamer Mode as the server sees it. AccessError 'not_found' on a server
    without it (the window then shows only the overlay part)."""
    return _streamer(client.request('GET', '/v1/streamer'))


def streamer_settings(client, enabled, handle=None):
    body = dict(enabled=bool(enabled))
    if handle is not None:
        body['tiktok_handle'] = handle
    return _streamer(client.request('POST', '/v1/streamer/settings', body))


def streamer_request(client, live_url):
    return _streamer(client.request('POST', '/v1/streamer/request', dict(live_url=live_url)))


def streamer_cancel(client):
    return _streamer(client.request('POST', '/v1/streamer/cancel', {}))
