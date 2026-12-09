"""Timed server access. No raw purchase key is saved or placed on a command line."""
import copy
import ctypes
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import time
from urllib.parse import urlsplit
from .install_config import ROOT
from .platform_os import IS_MACOS, IS_WINDOWS, app_data_dir

if IS_WINDOWS:
    from ctypes import wintypes

CLIENT_USER_AGENT = 'Mozilla/5.0 RoyaleMind-Client'
INFER_TIMEOUT_SECONDS = 3.0
CONTROL_TIMEOUT_SECONDS = 10.0

# Queue v2: the free queue is kept per edge region. The app tells the server which edge serves it (only these
# names; anything else is left out) once inference has picked one; before that the field is omitted.
EDGE_REGIONS = ('fra', 'gru', 'sin', 'syd', 'jnb')
_edge_region = None
USER_ID_PATTERN = re.compile(r'[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3}')


def note_edge_region(region):
    """Remember the edge region inference is served from (RemotePolicy calls this when it picks an edge)."""
    global _edge_region
    value = str(region or '').strip().lower()
    _edge_region = value if value in EDGE_REGIONS else None


def edge_region():
    """The last edge region this app was served from (fra, gru or sin), or None when not known."""
    return _edge_region


def free_region(service_url=None):
    """The region free turns name: the player's choice (access tiers, only against a key server that has them), else
    the edge region inference was served from (queue v2's fallback, as in 0.5.129), else None. North America East
    (iad) is sent as na: it waits in the key server's North America line (the key server has no iad region). Never
    raises."""
    try:
        from .access_tiers import effective_region, queue_region
        chosen = queue_region(effective_region(service_url))
    except Exception:
        chosen = None
    return chosen or edge_region()


def clean_user_id(value):
    """The server's display user ID ('A1B2-C3D4-E5F6-A7B8'), or None for anything else."""
    return value if isinstance(value, str) and USER_ID_PATTERN.fullmatch(value) else None


def _create_connection_ipv4_first(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """Connect preferring IPv4 before IPv6 so broken dual-stack/IPv6 routes don't burn the timeout."""
    host, port = address
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if not infos:
        raise OSError('getaddrinfo returns an empty list')
    ipv4 = [info for info in infos if info[0] == socket.AF_INET]
    other = [info for info in infos if info[0] != socket.AF_INET]
    ordered = ipv4 + other
    last_err = None
    has_timeout = timeout is not socket._GLOBAL_DEFAULT_TIMEOUT and timeout is not None
    per_attempt = min(float(timeout), 3.0) if (has_timeout and len(ordered) > 1) else timeout
    for af, socktype, proto, _canonname, sa in ordered:
        sock = None
        try:
            sock = socket.socket(af, socktype, proto)
            if per_attempt is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(per_attempt)
            if source_address:
                sock.bind(source_address)
            sock.connect(sa)
            if has_timeout:
                sock.settimeout(float(timeout))
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            return sock
        except OSError as err:
            last_err = err
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    if last_err is not None:
        raise last_err
    raise OSError('Unable to connect')


class _NoDelayHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = _create_connection_ipv4_first(
            (self.host, self.port), self.timeout, self.source_address
        )
        if self._tunnel_host:
            self._tunnel()


def _bundled_ca_file():
    """Mozilla's CA list shipped with the app (certifi), or None when it is not there. Never raises."""
    try:
        import certifi
        path = certifi.where()
    except Exception:
        return None
    return path if path and os.path.isfile(path) else None


_tls_context = None


def tls_context():
    """The TLS context for the app's HTTPS connections: Python's default (the PC's own trusted roots, full certificate
    and host name checks) plus the CA list shipped with the app. Ticket 1578509937678483587: Windows downloads a root
    such as ISRG Root X1 (Let's Encrypt, used by the edge regions) only when Windows itself first needs it, so browsers
    and curl worked while the app, which reads only the roots already on the PC, failed 'unable to get local issuer
    certificate'. Adding trust anchors never weakens the checks. Built once and shared (an SSLContext is thread safe)."""
    global _tls_context
    context = _tls_context
    if context is None:
        context = ssl.create_default_context()
        extra = _bundled_ca_file()
        if extra:
            try:
                context.load_verify_locations(cafile=extra)
            except (OSError, ValueError, ssl.SSLError):
                pass
        _tls_context = context
    return context


class _NoDelayHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, context=None, **kwargs):
        super().__init__(*args, context=context if context is not None else tls_context(), **kwargs)

    def connect(self):
        sock = _create_connection_ipv4_first(
            (self.host, self.port), self.timeout, self.source_address
        )
        self.sock = sock
        if self._tunnel_host:
            self._tunnel()
            server_hostname = self._tunnel_host
        else:
            server_hostname = self.host
        self.sock = self._context.wrap_socket(self.sock, server_hostname=server_hostname)


def _default_port(parsed):
    return parsed.port if parsed.port is not None else (443 if parsed.scheme == 'https' else 80)


def _open_http_connection(parsed, timeout):
    cls = _NoDelayHTTPSConnection if parsed.scheme == 'https' else _NoDelayHTTPConnection
    return cls(parsed.hostname, _default_port(parsed), timeout=timeout)


def network_error_kind(error: Exception | None, status: int | None = None) -> str:
    """A short code for why a request failed (ticket 1578509937678483587): 'tls' (certificate check: antivirus HTTPS
    scanning, a proxy, or a wrong PC clock), 'tls_handshake' (the secure connection was cut), 'dns', 'timeout', 'refused',
    'reset', 'http' (status not 200), 'blocked' (HTTP 403), 'bad_answer' (not a health answer) or 'network'."""
    if isinstance(error, ssl.SSLCertVerificationError):
        return 'tls'
    if isinstance(error, ssl.SSLError):
        return 'tls_handshake'
    if isinstance(error, socket.gaierror):
        return 'dns'
    if isinstance(error, (TimeoutError, socket.timeout)):
        return 'timeout'
    if isinstance(error, ConnectionRefusedError):
        return 'refused'
    if isinstance(error, (ConnectionResetError, ConnectionAbortedError)):   # http.client.RemoteDisconnected included
        return 'reset'
    if status == 403:
        return 'blocked'
    if status is not None and status != 200:
        return 'http'
    if isinstance(error, (ValueError, http.client.HTTPException)):
        return 'bad_answer'
    return 'network'


def _network_reason(error: Exception | None, status: int | None = None, bad_answer: bool = True) -> str:
    """The plain reason _format_offline_error puts in its message (also written to the app log by the region pings).
    bad_answer=False keeps _format_offline_error's older wording for an answer that is not JSON."""
    kind = network_error_kind(error, status)
    if kind in ('tls', 'tls_handshake'):
        return 'TLS/certificate check failed — check PC date/time, VPN, or antivirus HTTPS scanning'
    if kind == 'dns':
        return 'DNS lookup failed — check your internet or try DNS 1.1.1.1 / 8.8.8.8'
    if kind == 'timeout':
        return 'connection timed out'
    if kind in ('refused', 'reset'):
        return 'connection blocked or reset by firewall, VPN, or ISP'
    if kind == 'blocked':
        return 'blocked by network/proxy (HTTP 403)'
    if kind == 'http':
        return f'server gateway returned HTTP {status}'
    if kind == 'bad_answer' and bad_answer:
        return 'unexpected answer from the server'
    return 'network connection failed'


def network_error_detail(error: Exception | None, status: int | None = None) -> str:
    """_network_reason plus the low-level cause (e.g. the certificate check's message), for the app log only."""
    reason = _network_reason(error, status)
    if isinstance(error, ssl.SSLCertVerificationError) and getattr(error, 'verify_message', None):
        cause = f'{error.verify_message} (code {error.verify_code})'
    elif isinstance(error, ssl.SSLError):
        cause = str(getattr(error, 'reason', None) or error)
    elif error is not None:
        cause = f'{type(error).__name__}: {error}'
    else:
        cause = None
    return f'{reason} [{cause[:200]}]' if cause else reason


def _format_offline_error(route: str, error: Exception, status: int | None = None) -> str:
    reason = _network_reason(error, status, bad_answer=False)
    if route == '/v1/activate':
        return (
            f'Cannot reach the AI access server while activating your key ({reason}). '
            'Check your connection, VPN, or antivirus/firewall and try again.'
        )
    if route == '/v1/activate/free':
        return (
            f'Cannot reach the AI access server while activating the free tier ({reason}). '
            'Check your connection, VPN, or antivirus/firewall and try again.'
        )
    return f'Cannot reach the AI access server ({reason}). Autoplay stopped; check your connection.'


def _server_update(route, status, raw, codes, path='/v1/model'):
    """The service's own JSON answer to the pre-match model check while it updates, else None.
    (Also used for the Supporter pass: a 503 'supporter_off'/'supporter_unavailable' is the server's answer, not an outage.)"""
    if status != 503 or route.split('?', 1)[0] != path:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    if not isinstance(data, dict) or data.get('error') not in codes or not isinstance(data.get('message'), str):
        return None
    return data


class AccessError(ValueError):
    def __init__(self,message,code='unknown',details=None,status=None):
        self.code=code
        self.details=details or {}
        self.status=status          # the HTTP status of a refusal, when the server answered one
        super().__init__(message)


FEATURES = ['free-queue-1']     # this app waits in the free-play queue and stops at match boundaries


def settings():
    manifest = ROOT/'bundle-manifest.json'
    required=manifest.exists() and json.loads(manifest.read_text()).get('access_mode')=='server'
    dynamic=ROOT/'runtime/access-settings.json'
    if dynamic.exists() and not required:
        data=json.loads(dynamic.read_text(encoding='utf-8'))
        if data.get('mode')!='server' or data.get('product')!='larryzero-p16':raise AccessError('Invalid access service settings.')
        return data
    path = ROOT/'access-config.json'
    if path.exists():
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('mode') != 'server' or data.get('product') != 'larryzero-p16':
            raise AccessError('This AI package has an invalid access configuration.')
        return data
    manifest = ROOT/'bundle-manifest.json'
    if manifest.exists() and json.loads(manifest.read_text()).get('access_mode') == 'server':
        raise AccessError('Access configuration is missing. Reinstall the customer package.')
    return None


KEYCHAIN_SERVICE = 'com.royalemind.desktop.access'
MACOS_KEYCHAIN_CACHE_TTL = 5.0


def _keychain_read(account: str) -> bytes | None:
    import base64, subprocess
    proc = subprocess.run(
        ['/usr/bin/security', 'find-generic-password', '-s', KEYCHAIN_SERVICE, '-a', account, '-w'],
        capture_output=True, text=True, timeout=10,
    )
    if proc.returncode != 0:
        return None
    raw = proc.stdout.strip()
    if not raw:
        return None
    try:
        return base64.b64decode(raw.encode('ascii'), validate=True)
    except Exception as error:
        raise AccessError('Saved activation could not be opened from macOS Keychain.') from error


def _keychain_write(account: str, payload: bytes) -> None:
    import base64, subprocess
    encoded = base64.b64encode(payload).decode('ascii')
    proc = subprocess.run(
        ['/usr/bin/security', 'add-generic-password', '-U', '-s', KEYCHAIN_SERVICE, '-a', account, '-w', encoded],
        capture_output=True, text=True, timeout=10,
    )
    if proc.returncode != 0:
        raise AccessError('macOS Keychain could not store this activation. Allow Keychain access and try again.')


def protect(data, decrypt=False):
    """Windows DPAPI CurrentUser scope (macOS uses Keychain via AccessClient). No plaintext fallback."""
    if not IS_WINDOWS:
        raise AccessError('Customer credentials require OS credential protection (Windows DPAPI or macOS Keychain).')
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    method = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    method.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    method.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not method(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise AccessError('Windows could not protect/unprotect this installation. Activate again on this Windows account.')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


class AccessClient:
    def __init__(self, config=None, credential_path=None):
        self.config = config or settings()
        if not self.config:
            raise AccessError('This is a local preview, not a customer access package.')
        self.url = urlsplit(self.config['service_url'])
        loopback = self.url.hostname in ('127.0.0.1', 'localhost', '::1')
        if (self.url.scheme != 'https' and not (self.url.scheme == 'http' and loopback and self.config.get('development_loopback'))
                or self.url.username or self.url.password or self.url.query or self.url.fragment or not self.url.hostname):
            raise AccessError('A secure HTTPS AI service URL is required.')
        identity = hashlib.sha256((self.config['service_url'] + self.config['product']).encode()).hexdigest()[:24]
        self._identity = identity
        self._custom_credential_path = credential_path is not None
        self.path = Path(credential_path) if credential_path else app_data_dir()/'access'/f'{identity}.bin'
        self.token, self.connection = None, None
        self.deadline, self.session_deadline = 0., 0.
        self._creds_cache = None
        self._creds_stat = None
        self._creds_expires = 0.0

    def credentials(self, create=False):
        if IS_MACOS and not self._custom_credential_path:
            if self._creds_cache is not None and time.monotonic() < self._creds_expires:
                return copy.deepcopy(self._creds_cache)
            raw = _keychain_read(self._identity)
            if raw is not None:
                try:
                    loaded = json.loads(raw)
                except ValueError as error:
                    raise AccessError('Saved activation could not be opened on this Mac account.') from error
                if isinstance(loaded, dict):
                    self._creds_cache = copy.deepcopy(loaded)
                    self._creds_stat = None
                    self._creds_expires = time.monotonic() + MACOS_KEYCHAIN_CACHE_TTL
                    return copy.deepcopy(loaded)
                return loaded
            self._creds_cache = None
            self._creds_stat = None
            self._creds_expires = 0.0
        else:
            try:
                st = self.path.stat()
            except FileNotFoundError:
                st = None
                self._creds_cache = None
                self._creds_stat = None
                self._creds_expires = 0.0
            except OSError as error:
                raise AccessError('Saved activation could not be opened on this Windows account.') from error
            if st is not None:
                stat_key = (st.st_mtime_ns, st.st_size, st.st_ino)
                if self._creds_cache is not None and self._creds_stat == stat_key:
                    return copy.deepcopy(self._creds_cache)
                try:
                    loaded = json.loads(protect(self.path.read_bytes(), decrypt=True))
                except (ValueError, OSError) as error:
                    raise AccessError('Saved activation could not be opened on this Windows account.') from error
                if isinstance(loaded, dict):
                    self._creds_cache = copy.deepcopy(loaded)
                    self._creds_stat = stat_key
                    return copy.deepcopy(loaded)
                return loaded
        if not create:
            raise AccessError('Enter your access key in the Access tab to activate this AI.','access_required')
        data = dict(device=secrets.token_urlsafe(24), credential=secrets.token_urlsafe(32))
        self.save(data)
        return copy.deepcopy(data)

    def save(self, data):
        if IS_MACOS and not self._custom_credential_path:
            _keychain_write(self._identity, json.dumps(data).encode('utf-8'))
            self._creds_cache = copy.deepcopy(data) if isinstance(data, dict) else None
            self._creds_stat = None
            self._creds_expires = time.monotonic() + MACOS_KEYCHAIN_CACHE_TTL if self._creds_cache is not None else 0.0
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Unique temporary files avoid collisions with the autoplay subprocess.
        temporary = self.path.with_suffix('.' + secrets.token_hex(6) + '.tmp')
        try:
            temporary.write_bytes(protect(json.dumps(data).encode()))
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)
        try:
            st = self.path.stat()
            self._creds_stat = (st.st_mtime_ns, st.st_size, st.st_ino)
            self._creds_cache = copy.deepcopy(data) if isinstance(data, dict) else None
        except OSError:
            self._creds_cache = None
            self._creds_stat = None

    # Transient failures (a stalled upload through the tunnel, a dropped keep-alive
    # connection, a Cloudflare 502/524 page) are retried on a fresh connection.
    # Activation is never retried: it is the one call that must not repeat.
    RETRY_ROUTES = ('/v1/infer', '/v1/session', '/v1/status', '/v1/model', '/v1/release', '/v1/free/turn',
                    '/v1/edge/heartbeat', '/v1/leaderboard/profile', '/v1/leaderboard/match')     # each is safe to repeat
    RETRY_ATTEMPTS = 3
    RETRY_BUDGET_SECONDS = 6.0
    TRANSIENT_STATUS = (502, 503, 504, 520, 521, 522, 523, 524)
    # The pre-match model check reports these service answers as themselves, not as an outage: the app
    # then waits between matches (live_client/server_wait.py, docs/DRAIN.md). Every other route keeps
    # treating a 503 as offline, so a match in progress keeps its offline grace.
    SERVER_UPDATE_CODES = ('draining', 'model_release_mismatch')
    # Access tiers: on these routes a 404 means "an older server", even without a JSON body ...
    NOT_FOUND_ROUTES = ('/v1/free/estimate', '/v1/supporter', '/v1/supporter/checkout', '/v1/link/code',
                        '/v1/streamer', '/v1/streamer/settings', '/v1/streamer/request', '/v1/streamer/cancel',
                        '/v1/activate/free')
    # ... and on these a non-JSON 429 means "busy". Every other route treats a non-JSON answer as offline.
    BUSY_ROUTES = NOT_FOUND_ROUTES + ('/v1/free/turn',)

    def request(self, method, route, data=None, authenticated=True):
        attempts = self.RETRY_ATTEMPTS if route.split('?', 1)[0] in self.RETRY_ROUTES else 1
        started = time.monotonic()
        for attempt in range(1, attempts + 1):
            try:
                return self._request_once(method, route, data, authenticated)
            except AccessError as error:
                if (error.code != 'offline' or attempt == attempts
                        or time.monotonic() - started >= self.RETRY_BUDGET_SECONDS):
                    raise
                time.sleep(0.15 * attempt)

    def _request_once(self, method, route, data=None, authenticated=True):
        if authenticated:
            self.ensure_session()
        headers = {'Content-Type': 'application/json', 'User-Agent': CLIENT_USER_AGENT}
        if authenticated:
            headers.update(Authorization='Bearer ' + self.token,
                           **{'X-RoyalMind-Device': self.credentials()['device']})
        timeout = INFER_TIMEOUT_SECONDS if route == '/v1/infer' else CONTROL_TIMEOUT_SECONDS
        response_status = None
        try:
            if self.connection is None:
                self.connection = _open_http_connection(self.url, timeout)
            else:
                self.connection.timeout = timeout
                if getattr(self.connection, 'sock', None) is not None:
                    self.connection.sock.settimeout(timeout)
            self.connection.request(method, self.url.path.rstrip('/') + route,
                                    body=None if data is None else json.dumps(data, separators=(',', ':')), headers=headers)
            response = self.connection.getresponse()
            response_status = response.status
            raw = response.read(250001)
            if len(raw) > 250000:
                raise AccessError('AI service response was too large. Autoplay stopped.')
            if response.status in self.TRANSIENT_STATUS:
                update = _server_update(route, response.status, raw, self.SERVER_UPDATE_CODES)
                if update is not None:
                    raise AccessError(update['message'], update['error'])
                off = _server_update(route, response.status, raw, ('supporter_off', 'supporter_unavailable'),
                                     path='/v1/supporter/checkout')
                if off is not None:
                    raise AccessError(off['message'], off['error'], status=503)
                raise OSError(f'AI service gateway returned {response.status}')
            base_route = route.split('?', 1)[0]
            tier_route = base_route in self.NOT_FOUND_ROUTES
            try:
                result = json.loads(raw)
            except ValueError:
                # Access-tier routes only: an older server without the route (404) or a rate limiter's page (429) is
                # the server's answer. Every other route keeps treating a non-JSON answer as offline (retry, failover).
                if tier_route and response.status == 404:
                    raise AccessError('This is not available on this server yet.', 'not_found', status=404) from None
                if base_route in self.BUSY_ROUTES and response.status == 429:
                    raise AccessError('The server is busy. Try again in a minute.', 'rate_limited', status=429) from None
                raise
            if response.status != 200:
                if not isinstance(result, dict):
                    raise ValueError('AI service returned an unexpected answer')
                code = result.get('error') or ('not_found' if tier_route and response.status == 404 else 'unknown')
                raise AccessError(result.get('message', 'AI access was denied. Activate a valid key.'),code,
                                  {k: v for k, v in result.items() if k not in ('error', 'message')},status=response.status)
            return result
        except AccessError:
            self.close()
            raise
        except (OSError, http.client.HTTPException, ValueError) as error:
            self.close()
            raise AccessError(_format_offline_error(route, error, response_status), 'offline') from error

    def accept(self, result, started):
        if result.get('lifetime') is True and result['expires_at'] is None:
            self.deadline = float('inf')
        else:
            self.deadline = started + max(0, result['expires_at'] - result['server_time'])
        if 'token' in result:
            self.token = result['token']
            self.session_deadline = started + max(0, result['session_expires_at'] - result['server_time'])
        self.assert_active()

    def activate(self, key):
        data = self.credentials(create=True)
        started = time.monotonic()
        result = self.request('POST', '/v1/activate', dict(key=key.strip(), product=self.config['product'],
                              device=data['device'], credential=data['credential'], features=FEATURES), authenticated=False)
        return self._activated(data, result, started, key.strip()[-4:])

    def activate_free(self):
        """One-click free tier: the server makes this installation's free license; the app holds no free key."""
        data = self.credentials(create=True)
        started = time.monotonic()
        try:
            result = self.request('POST', '/v1/activate/free', dict(product=self.config['product'],
                                  device=data['device'], credential=data['credential'], features=FEATURES),
                                  authenticated=False)
        except AccessError as error:
            if error.code == 'not_found':       # a server from before the one-click free tier
                raise AccessError('The free tier button is not available on this server yet. '
                                  'Use a different key instead.', 'not_found', status=404) from None
            raise
        return self._activated(data, result, started, None)

    def _activated(self, data, result, started, key_hint):
        """Save an activation answer (pasted key or free tier) and start its session."""
        data['license_id'] = result['license_id']
        data['free'] = result.get('free') is True
        if key_hint:
            data['key_hint'] = key_hint
        else:
            data.pop('key_hint', None)     # free tier: no key, never show the previous key's ending
        data['access_summary']={k:result.get(k) for k in ('activated_at','duration_seconds','lifetime','expires_at','server_time')}
        user_id = clean_user_id(result.get('user_id'))
        if user_id:
            data['user_id'] = user_id
        else:
            data.pop('user_id', None)      # old server or another key: never show the previous licence's ID
        self.save(data)
        self.accept(result, started)
        return result

    def ensure_session(self):
        # A session capped by license expiry cannot be extended. Reuse it until
        # that boundary instead of refreshing on every request in the last minute.
        margin = 60 if self.session_deadline < self.deadline - 1 else 0
        if self.token and time.monotonic() < self.session_deadline - margin:
            self.assert_active()
            return
        data = self.credentials()
        if not data.get('license_id'):
            raise AccessError('Enter an access key to complete activation.','access_required')
        started = time.monotonic()
        body = {k: v for k, v in data.items() if k != 'user_id'}
        result = self.request('POST', '/v1/session', dict(product=self.config['product'], token=self.token, **body), authenticated=False)
        self.accept(result, started)
        self.remember_user_id(result)

    def status(self):
        started = time.monotonic()
        result = self.request('GET', '/v1/status')
        self.accept(result, started)
        self.remember_user_id(result, result.get('free_play'))
        return result

    def free_turn(self, rejoin=False, settle=False, queue=True):
        """Free play, at a match boundary: holds a place, or raises AccessError 'free_queue' with the queue place.
        rejoin=True only when the user pressed Start: a used-up turn queues again only then.
        settle=True after a match: gives a used-up turn's place back at once. queue=False: never join the queue.
        Sends the region the player chose (access tiers: na, fra, gru or sin), else the edge region when known: the
        server reads only the fields it knows (access_service body()/free_turn use data.get), so older servers ignore it."""
        body = dict(rejoin=bool(rejoin), settle=bool(settle), queue=bool(queue))
        region = free_region(self.config.get('service_url'))
        if region:
            body['region'] = region
        try:
            result = self.request('POST', '/v1/free/turn', body)
        except AccessError as error:
            self.remember_user_id((error.details or {}).get('free_play'))
            raise
        self.remember_user_id(result, result.get('free_play') if isinstance(result, dict) else None)
        return result

    def user_id(self):
        """The last user ID the server gave this installation (saved, so it shows offline too), or None."""
        try:
            return clean_user_id(self.credentials().get('user_id'))
        except AccessError:
            return None

    def remember_user_id(self, *answers):
        """Save the first valid user_id found in these server answers when it changed. Never raises."""
        for answer in answers:
            user_id = clean_user_id(answer.get('user_id')) if isinstance(answer, dict) else None
            if not user_id:
                continue
            try:
                data = self.credentials()
                if data.get('user_id') != user_id:
                    data['user_id'] = user_id
                    self.save(data)
            except (AccessError, OSError, ValueError):
                pass
            return user_id
        return None

    def license_id(self):
        """The licence this PC is activated with (read from the saved activation; no network), or None."""
        try:
            return self.credentials().get('license_id')
        except AccessError:
            return None

    def leaderboard(self):
        """This installation's leaderboard name, whether it is on, and its counted results."""
        return self.request('GET', '/v1/leaderboard/profile')

    def set_leaderboard(self, name, enabled, license_id):
        """name=None keeps the current name (or, with enabled=False, never had one). license_id: the key this choice is
        for; the service refuses it for any other key (lb_wrong_key)."""
        return self.request('POST', '/v1/leaderboard/profile', dict(name=name, enabled=bool(enabled), license=license_id))

    def report_match(self, match, session, license_id):
        return self.request('POST', '/v1/leaderboard/match', dict(match=match, session=session, license=license_id))

    def upload_replay(self, events_gz, meta, timeout=10.0):
        """Upload a gzipped anonymized battle replay directly to the primary Mac access server."""
        import base64
        self.ensure_session()
        data = self.credentials()
        meta_b64 = base64.urlsafe_b64encode(
            json.dumps(meta, separators=(',', ':')).encode('utf-8')
        ).rstrip(b'=').decode('ascii')
        headers = {
            'Content-Type': 'application/gzip',
            'User-Agent': CLIENT_USER_AGENT,
            'Authorization': 'Bearer ' + self.token,
            'X-RoyalMind-Device': data['device'],
            'X-RoyalMind-Replay-Meta': meta_b64,
        }
        parsed = self.url
        conn = _open_http_connection(parsed, timeout)
        try:
            conn.request('POST', parsed.path.rstrip('/') + '/v1/replays', body=events_gz, headers=headers)
            response = conn.getresponse()
            raw = response.read(65537)
            if response.status != 200:
                try:
                    err = json.loads(raw)
                    raise AccessError(err.get('message', 'Replay upload rejected.'), err.get('error', 'unknown'))
                except (ValueError, AttributeError):
                    raise AccessError(f'Replay upload failed ({response.status}).', 'offline')
            return json.loads(raw)
        except AccessError:
            raise
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise AccessError('Cannot reach the AI access server for replay upload.', 'offline') from error
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def assert_active(self):
        if time.monotonic() >= self.deadline:
            raise AccessError('Your AI access has expired. Activate a new key to continue.','expired')

    def release(self):
        if self.token:
            try:
                self.request('POST', '/v1/release', {})
            except AccessError:
                pass
        self.close()

    def close(self):
        if self.connection:
            self.connection.close()
            self.connection = None
