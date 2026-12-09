"""Licensed server inference pinned to the rebuilt app's selected model, never an older fallback.

Supports packed-v1 compact binary payloads, local WAIT short-circuiting when no card is affordable,
and automatic regional edge inference (e.g. Fly.io Frankfurt/Singapore) when closer than the primary
Mac key server, with background license heartbeats and transparent failover back to the primary server.
"""
import base64
from concurrent.futures import ThreadPoolExecutor
import copy
import errno
import hashlib
import http.client
import io
import ipaddress
import json
import os
import select
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit
import urllib.request
import zlib
import numpy as np
from .access_client import (
    AccessClient,
    AccessError,
    CLIENT_USER_AGENT,
    note_edge_region,
    _NoDelayHTTPConnection,
    _NoDelayHTTPSConnection,
    _default_port,
)
from .access_tiers import EDGE_REGIONS,NA,NA_EAST,effective_region
from .model_source import choose,check_model
from .install_config import ROOT

LOCAL_WAIT_REFRESH_SECONDS=2.0
EDGE_REPROBE_COOLDOWN_SECONDS=60.0
DEFAULT_EDGE_URL='https://royalemind-edge.fly.dev'      # access_tiers.DEFAULT_EDGE_URL; the config's edge_url replaces it
EDGE_HEARTBEAT_SECONDS=8.0
EDGE_WIN_MARGIN_MS=15.0

_IN_PROGRESS_ERRNOS=frozenset(
    code for code in (
        getattr(errno,'EINPROGRESS',None),
        getattr(errno,'EWOULDBLOCK',None),
        getattr(errno,'EALREADY',None),
        getattr(errno,'WSAEWOULDBLOCK',None),
        getattr(errno,'WSAEINPROGRESS',None),
        10035,
        10036,
        10037,
    )
    if code is not None
)


def pack_infer_payload(product,observation,mask):
    obs_bytes=np.asarray(observation,dtype='<i4').tobytes()
    mask_bytes=np.packbits(np.asarray(mask,dtype=np.uint8),bitorder='little').tobytes()
    return dict(
        product=product,
        observation_z=base64.b64encode(zlib.compress(obs_bytes,level=1)).decode('ascii'),
        mask_z=base64.b64encode(zlib.compress(mask_bytes,level=1)).decode('ascii'),
    )


class _ProbeResponseStream(io.RawIOBase):
    """Read HTTP response bytes with one deadline and interruptible socket waits."""

    def __init__(self,sock,stop,deadline):
        self.sock=sock
        self.stop=stop
        self.deadline=deadline
        # Keep the descriptor alive if HTTPConnection sees Connection: close.
        self.raw=sock.makefile('rb',buffering=0)
        sock.setblocking(False)

    def makefile(self,mode):
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self,buffer):
        while not self.stop.is_set():
            remaining=self.deadline-time.monotonic()
            if remaining<=0:
                raise TimeoutError('Health response timed out')
            reading=[self.sock]
            writing=[]
            try:
                count=self.raw.readinto(buffer)
                if count is not None:
                    return count
            except ssl.SSLWantReadError:
                pass
            except ssl.SSLWantWriteError:
                reading,writing=[],[self.sock]
            select.select(reading,writing,[],min(.05,remaining))
        raise InterruptedError('Health probe stopped')

    def close(self):
        self.raw.close()
        super().close()


_DNS_LOCK=threading.Lock()
_DNS_INFLIGHT={}
_DNS_CACHE={}
_DNS_CACHE_TTL_SECONDS=60.0
_DNS_MAX_INFLIGHT=2


def _resolve_cancellable(host,port,*,deadline,stop):
    if stop.is_set():
        raise InterruptedError('Health probe stopped')
    if deadline-time.monotonic()<=0:
        raise TimeoutError('Health DNS lookup timed out')
    try:
        ipaddress.ip_address(host)
        is_literal=True
    except ValueError:
        is_literal=False
    if is_literal:
        infos=socket.getaddrinfo(host,port,0,socket.SOCK_STREAM)
    else:
        key=(host,port)
        now=time.monotonic()
        entry=None
        spawn_lookup=False
        with _DNS_LOCK:
            cached=_DNS_CACHE.get(key)
            if cached is not None and now<cached[1]:
                infos=cached[0]
            else:
                infos=None
                entry=_DNS_INFLIGHT.get(key)
                if entry is None:
                    if len(_DNS_INFLIGHT)>=_DNS_MAX_INFLIGHT:
                        raise TimeoutError('Health DNS resolver busy')
                    entry={'done':threading.Event(),'infos':None,'err':None}
                    _DNS_INFLIGHT[key]=entry
                    spawn_lookup=True
        if infos is None:
            if spawn_lookup:
                def _lookup():
                    try:
                        res=socket.getaddrinfo(host,port,0,socket.SOCK_STREAM)
                        entry['infos']=res
                        if res:
                            with _DNS_LOCK:
                                _DNS_CACHE[key]=(res,time.monotonic()+_DNS_CACHE_TTL_SECONDS)
                    except Exception as err:
                        entry['err']=err
                    finally:
                        with _DNS_LOCK:
                            if _DNS_INFLIGHT.get(key) is entry:
                                _DNS_INFLIGHT.pop(key,None)
                        entry['done'].set()
                try:
                    threading.Thread(target=_lookup,name='royalemind-probe-dns',daemon=True).start()
                except BaseException as start_err:
                    entry['err']=start_err
                    with _DNS_LOCK:
                        if _DNS_INFLIGHT.get(key) is entry:
                            _DNS_INFLIGHT.pop(key,None)
                    entry['done'].set()
                    raise
            done=entry['done']
            while not done.is_set():
                if stop.is_set():
                    raise InterruptedError('Health probe stopped')
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise TimeoutError('Health DNS lookup timed out')
                done.wait(min(.05,remaining))
            if entry['err'] is not None:
                raise entry['err']
            infos=entry['infos']
    if not infos:
        raise OSError('getaddrinfo returns an empty list')
    ipv4=[info for info in infos if info[0]==socket.AF_INET]
    other=[info for info in infos if info[0]!=socket.AF_INET]
    return ipv4+other


def _connect_cancellable(host,port,*,timeout,deadline,stop,tls_context=None,ip_override=None):
    lookup_host=ip_override if ip_override else host
    infos=_resolve_cancellable(lookup_host,port,deadline=deadline,stop=stop)
    last_err=None
    for af,socktype,proto,_canon,sa in infos:
        if stop.is_set():
            raise InterruptedError('Health probe stopped')
        remaining=deadline-time.monotonic()
        if remaining<=0:
            break
        attempt_deadline=min(deadline,time.monotonic()+min(float(timeout),3.0)) if len(infos)>1 else deadline
        sock=None
        try:
            sock=socket.socket(af,socktype,proto)
            sock.setblocking(False)
            try:
                sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            except OSError:
                pass
            err=sock.connect_ex(sa)
            if err in _IN_PROGRESS_ERRNOS:
                while True:
                    if stop.is_set():
                        raise InterruptedError('Health probe stopped')
                    rem=attempt_deadline-time.monotonic()
                    if rem<=0:
                        raise TimeoutError('Health connect timed out')
                    _,writable,exceptional=select.select([],[sock],[sock],min(.05,rem))
                    if writable or exceptional:
                        so_err=sock.getsockopt(socket.SOL_SOCKET,socket.SO_ERROR)
                        if so_err!=0:
                            raise OSError(so_err,os.strerror(so_err))
                        break
            elif err!=0:
                raise OSError(err,os.strerror(err))
            if tls_context is not None:
                sock=tls_context.wrap_socket(sock,server_hostname=host,do_handshake_on_connect=False)
                sock.setblocking(False)
                while True:
                    if stop.is_set():
                        raise InterruptedError('Health probe stopped')
                    rem=deadline-time.monotonic()
                    if rem<=0:
                        raise TimeoutError('Health TLS handshake timed out')
                    try:
                        sock.do_handshake()
                        break
                    except ssl.SSLWantReadError:
                        select.select([sock],[],[],min(.05,rem))
                    except ssl.SSLWantWriteError:
                        select.select([],[sock],[],min(.05,rem))
            return sock
        except InterruptedError:
            if sock is not None:
                try:sock.close()
                except OSError:pass
            raise
        except (OSError,TimeoutError) as ex:
            last_err=ex
            if sock is not None:
                try:sock.close()
                except OSError:pass
        except BaseException:
            if sock is not None:
                try:sock.close()
                except OSError:pass
            raise
    if last_err is not None:
        raise last_err
    raise TimeoutError('Health connect timed out')


def _sendall_cancellable(sock,data,*,deadline,stop):
    view=memoryview(data)
    sent=0
    total=len(view)
    while sent<total:
        if stop.is_set():
            raise InterruptedError('Health probe stopped')
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise TimeoutError('Health write timed out')
        try:
            count=sock.send(view[sent:])
            if count==0:
                raise ConnectionError('Health probe socket closed during write')
            sent+=count
        except (BlockingIOError,ssl.SSLWantWriteError):
            select.select([],[sock],[],min(.05,remaining))
        except ssl.SSLWantReadError:
            select.select([sock],[],[],min(.05,remaining))


def _probe_health(base_url,timeout=3.0,wake_timeout=12.0,stop=None,ip_override=None,headers=None):
    """Measure warm keep-alive /health RTT (ms) and return (rtt_ms, payload_dict) or (None, None).
    headers: extra request headers (access tiers: fly-prefer-region on the edge); names/values must be plain tokens."""
    # One shared overall deadline from entry across TLS setup, connect, cold wake, and warm RTT.
    overall_deadline=time.monotonic()+max(float(wake_timeout),float(timeout))
    parsed=urlsplit(base_url)
    if parsed.scheme not in ('http','https') or not parsed.hostname:
        return None,None
    stop_event=stop if stop is not None else threading.Event()
    if stop_event.is_set() or time.monotonic()>=overall_deadline:
        return None,None
    port=_default_port(parsed)
    cls=_NoDelayHTTPSConnection if parsed.scheme=='https' else _NoDelayHTTPConnection
    path=parsed.path.rstrip('/')+'/health'
    conn=None
    sock=None
    try:
        conn=cls(parsed.hostname,port,timeout=timeout)
        tls_context=getattr(conn,'_context',None) if parsed.scheme=='https' else None
        if stop_event.is_set() or time.monotonic()>=overall_deadline:
            return None,None
        host_hdr=f'[{conn.host}]' if ':' in conn.host else conn.host
        default_port=443 if parsed.scheme=='https' else 80
        if conn.port!=default_port:
            host_hdr=f'{host_hdr}:{conn.port}'
        extra=''.join(f'{k}: {v}\r\n' for k,v in (headers or {}).items()
                      if str(k).replace('-','').isalnum() and str(v).replace('-','').isalnum())
        req_bytes=(
            f'GET {path} HTTP/1.1\r\n'
            f'Host: {host_hdr}\r\n'
            f'Connection: keep-alive\r\n'
            f'User-Agent: {CLIENT_USER_AGENT}\r\n{extra}\r\n'
        ).encode('ascii')
        sock=_connect_cancellable(
            conn.host,
            conn.port,
            timeout=timeout,
            deadline=min(overall_deadline,time.monotonic()+float(timeout)),
            stop=stop_event,
            tls_context=tls_context,
            ip_override=ip_override,
        )
        # First call wakes a stopped/suspended Fly machine within overall_deadline;
        # second call measures true warm keep-alive RTT capped by both timeout and overall_deadline.
        data=None;rtt_ms=None
        for i in range(2):
            if stop_event.is_set():
                return None,None
            now=time.monotonic()
            if now>=overall_deadline:
                return None,None
            req_deadline=overall_deadline if i==0 else min(overall_deadline,now+float(timeout))
            if sock is None:
                sock=_connect_cancellable(
                    conn.host,
                    conn.port,
                    timeout=timeout,
                    deadline=min(req_deadline,time.monotonic()+float(timeout)),
                    stop=stop_event,
                    tls_context=tls_context,
                    ip_override=ip_override,
                )
            t0=time.perf_counter()
            _sendall_cancellable(sock,req_bytes,deadline=req_deadline,stop=stop_event)
            stream=_ProbeResponseStream(sock,stop_event,req_deadline)
            resp=http.client.HTTPResponse(stream,method='GET')
            try:
                resp.begin()
                raw=resp.read(65536)
                status=resp.status
                will_close=resp.will_close
            finally:
                resp.close()
            elapsed=(time.perf_counter()-t0)*1000.0
            if will_close:
                try:sock.close()
                except OSError:pass
                sock=None
            if status!=200:
                return None,None
            data=json.loads(raw)
            rtt_ms=elapsed
        return rtt_ms,data
    except Exception:
        return None,None
    finally:
        if sock is not None:
            try:sock.close()
            except Exception:pass
        if conn is not None:
            try:conn.close()
            except Exception:pass


def _machine_hint(resp):
    """The edge machine that answered (X-RoyalMind-Machine), or None. Empty/absent/odd values mean 'no preference'."""
    getheader=getattr(resp,'getheader',None)
    value=(getheader('X-RoyalMind-Machine') or '') if callable(getheader) else ''
    value=value.strip().lower() if isinstance(value,str) else ''
    return value if 8<=len(value)<=32 and all(c in '0123456789abcdef' for c in value) else None


class _EdgeClient:
    def __init__(self,base_url,device,home_region=None,prefer_region=None):
        self.url=urlsplit(base_url)
        self.device=device
        # Access tiers: the Fly region the player chose (fra, gru or sin), sent as fly-prefer-region on every request.
        self.prefer_region=prefer_region
        # The region the health probe reached (Fly's nearest with capacity). A machine in another region is never kept
        # as the preference, so a player who once spilled over to a far region comes back home on the next move.
        self.home_region=str(home_region).lower() if home_region else None
        self.connection=None
        # Sticky routing: ask Fly for the machine that answered last (fly-prefer-instance-id). That machine still holds
        # this player's recent thinking, so the next move is cheaper and faster. Fly falls back to any machine when it
        # is gone or full, and a crowded machine sends an empty hint so the player spreads out again.
        self.preferred_machine=None
        self._lock=threading.Lock()
        self._closed=False
        self._force_closed=False
        self._in_flight=0

    def _drop_conn(self,conn):
        with self._lock:
            if self.connection is conn:
                self.connection=None
        if conn is not None:
            try:conn.close()
            except Exception:pass

    def infer(self,token,payload):
        headers={
            'Content-Type':'application/json',
            'User-Agent':CLIENT_USER_AGENT,
            'Authorization':'Bearer '+token,
            'X-RoyalMind-Device':self.device,
        }
        if self.prefer_region:
            headers['fly-prefer-region']=self.prefer_region
        body=json.dumps(payload,separators=(',',':'))
        last_err=None
        last_conn=None
        with self._lock:
            if self._closed:
                raise AccessError('Edge node retired.','offline')
            self._in_flight+=1
        try:
            for attempt in range(2):
                with self._lock:
                    if self._closed:
                        raise AccessError('Edge node retired.','offline')
                    conn=self.connection
                    reused=conn is not None
                    if conn is None:
                        cls=_NoDelayHTTPSConnection if self.url.scheme=='https' else _NoDelayHTTPConnection
                        conn=cls(self.url.hostname,_default_port(self.url),timeout=2.0)
                        self.connection=conn
                    preferred=self.preferred_machine
                # Read per attempt: a busy answer on the first attempt clears it, so the retry lets Fly choose.
                # Fly's proxy consumes fly-prefer-instance-id, so the edge cannot count sticky hits from it; the same
                # id goes in our own X-RoyalMind-Prefer, which reaches the app (royalemind_edge_sticky_total).
                if preferred:
                    headers['fly-prefer-instance-id']=preferred
                    headers['X-RoyalMind-Prefer']=preferred
                else:
                    headers.pop('fly-prefer-instance-id',None)
                    headers.pop('X-RoyalMind-Prefer',None)
                last_conn=conn
                try:
                    conn.request('POST',self.url.path.rstrip('/')+'/v1/infer',body=body,headers=headers)
                    resp=conn.getresponse()
                    raw=resp.read(250001)
                    if len(raw)>250000:
                        raise OSError('edge response too large')
                    if resp.status in (502,503,504,520,521,522,523,524):
                        with self._lock:
                            self.preferred_machine=None      # busy or failing machine: let Fly pick another
                        raise OSError(f'edge status {resp.status}')
                    data=json.loads(raw)
                    if resp.status!=200:
                        code=data.get('error','unknown') if isinstance(data,dict) else 'unknown'
                        msg=data.get('message','Edge inference rejected.') if isinstance(data,dict) else 'Edge inference rejected.'
                        raise AccessError(msg,code)
                    with self._lock:
                        forced=self._force_closed
                        answered=str(data.get('region') or '').lower() if isinstance(data,dict) else ''
                        far=bool(self.home_region and answered and answered!=self.home_region)
                        self.preferred_machine=None if far else _machine_hint(resp)
                    if forced:
                        self._drop_conn(conn)
                        raise AccessError('Edge node closed.','offline')
                    return data
                except AccessError:
                    self._drop_conn(conn);raise
                except (OSError,http.client.HTTPException,ValueError) as err:
                    self._drop_conn(conn);last_err=err
                    # Only retry once when an idle keep-alive socket dropped; do not burn a second
                    # full timeout on a fresh connection before failing over to the primary server.
                    if not reused and isinstance(err,TimeoutError):
                        break
            with self._lock:
                self.preferred_machine=None      # timed out or failed twice: do not keep a stuck player on that machine
            raise AccessError('Edge node unreachable.','offline') from last_err
        finally:
            to_close=[]
            with self._lock:
                self._in_flight-=1
                if self._closed and self._in_flight==0 and self.connection is not None:
                    to_close.append(self.connection)
                    self.connection=None
                if self._closed and last_conn is not None and last_conn is not self.connection and last_conn not in to_close:
                    to_close.append(last_conn)
            for conn in to_close:
                try:conn.close()
                except Exception:pass

    def retire(self):
        """Stop future/retried requests and close the socket once idle, without interrupting an active infer()."""
        to_close=None
        with self._lock:
            self._closed=True
            if self._in_flight==0 and self.connection is not None:
                to_close=self.connection
                self.connection=None
        if to_close is not None:
            try:to_close.close()
            except Exception:pass

    def close(self):
        to_close=None
        with self._lock:
            self._closed=True
            self._force_closed=True
            if self.connection is not None:
                to_close=self.connection
                self.connection=None
        if to_close is not None:
            try:to_close.close()
            except Exception:pass


def approved_model():
    """The model this copy of the app is pinned to (checkpoint, ONNX, metadata, play rule)."""
    approved=ROOT/'runtime/licensed-model.json'
    if approved.is_file():
        return json.loads(approved.read_text(encoding='utf-8'))
    choice=choose();props=check_model(choice.path)
    return dict(checkpoint_sha256=choice.checkpoint_sha256,onnx_sha256=choice.sha256,
        metadata=json.loads(props['crforge.metadata']),play_rule=json.loads(props['royalmind.play_rule']))


class RemotePolicy:
    def __init__(self,client=None,clock=time.monotonic,probe_fn=_probe_health,*,probe_edge=True,async_edge_probe=False,start_heartbeat=True):
        self.client=client or AccessClient()
        self._expected=approved_model()
        self.clock=clock
        self._probe_fn=probe_fn
        self._client_lock=threading.Lock()
        self._last_server_call=0.0
        self._last_verified_at=0.0
        self._last_thinking=None
        self._last_hand=None
        self._last_tick=None
        self._edge_client=None
        self._edge_token=None
        self._edge_expires_at=0.0
        self._edge_url=None
        self._edge_allowed_urls=frozenset()
        self._edge_generation=0
        self._edge_region=None
        self._edge_lock=threading.Lock()
        self._hb_error=None
        self._hb_stop=threading.Event()
        self._hb_cond=threading.Condition()
        self._hb_call_lock=threading.Lock()
        self._hb_active=bool(start_heartbeat)
        self._hb_thread=None
        self._edge_probe_thread=None
        # Access tiers: a free licence gets an edge token only while its place (or queue spot) is in fra/gru/sin. When
        # the edge went off only because the token was missing (a place that lapsed between matches), the next answer
        # that carries a token again for the same edge is probed once more, through the same checks as at start. An
        # edge withdrawn for any other reason (another address, a failed probe) is not retried. None/'no_token'/'withdrawn'.
        self._probe_edge=bool(probe_edge)
        self._licence_free=False         # from the last access answer; unknown counts as paid
        self._edge_off_reason=None
        self._last_edge_url=None
        self._edge_reprobe_thread=None
        self._edge_retry_at=0.0          # clock time before which a failed re-probe is not tried again
        try:
            started=self.clock();data=self.client.request('GET','/v1/model');self.client.accept(data['access'],started)
            self._licence_free=isinstance(data.get('access'),dict) and data['access'].get('free') is True
            self._last_verified_at=started
            metadata,manifest,metadata_json=self._validate_model_data(data)
            self.metadata=metadata;self.manifest=dict(manifest,device='remote',inference_location='owner-server')
            self.metadata_json=metadata_json
            self.packed_infer='packed-v1' in (data.get('infer_encoding') or ())
            self._primary_packed=self.packed_infer
            schema=self.metadata.get('schema') or {}
            fields=schema.get('header_fields') or []
            self._hand_index=[i for i,n in enumerate(fields) if n=='hand_card']
            self._tick_index=fields.index('tick') if 'tick' in fields else None
            self._header_ints=schema.get('header_ints')
            self._entity_ints=schema.get('entity_ints')
            self._entity_count_index=fields.index('entity_count') if 'entity_count' in fields else None
            edge=data.get('edge')
            self.advertised_edge_url=(str(edge['url']).rstrip('/') if isinstance(edge,dict) and isinstance(edge.get('url'),str) and edge['url'].strip() and edge.get('token') else None)
            # Every edge url the server advertised with a token (the sidebar's AI model ping picks the Ashburn one for
            # North America East); empty without a token.
            self.advertised_edge_urls=self._advertised_edge_urls(edge) if self.advertised_edge_url else frozenset()
            if probe_edge and self._licence_free and not (isinstance(edge,dict) and edge.get('token')):
                # Free licences only (a paid key behaves exactly as 0.5.129): no token at start (queued, or a place in
                # na), so a later answer with a token for the server's edge (its url when the answer names one, else
                # the configured edge) is probed then, through the same checks.
                config=self.client.config if isinstance(getattr(self.client,'config',None),dict) else {}
                named=edge.get('url') if isinstance(edge,dict) else None
                self._last_edge_url=str(named or config.get('edge_url') or DEFAULT_EDGE_URL).rstrip('/')
                self._edge_off_reason='no_token'
            if probe_edge and isinstance(edge,dict) and edge.get('url') and edge.get('token'):
                with self._edge_lock:
                    self._edge_allowed_urls=self._advertised_edge_urls(edge)
                    probe_gen=self._edge_generation
                if async_edge_probe:
                    access_copy=copy.deepcopy(data.get('access'))
                    edge_copy=copy.deepcopy(edge)
                    def _run_edge_probe():
                        try:
                            self._maybe_enable_edge(edge_copy,access_copy,started,probe_gen=probe_gen)
                        except Exception:
                            pass
                    self._edge_probe_thread=threading.Thread(target=_run_edge_probe,name='royalemind-edge-probe',daemon=True)
                    self._edge_probe_thread.start()
                else:
                    self._maybe_enable_edge(edge,data.get('access'),started,probe_gen=probe_gen)
        except Exception:
            self._hb_stop.set()
            with self._edge_lock:
                if self._edge_client is not None:
                    self._edge_client.close();self._edge_client=None
                    note_edge_region(None)
            self.client.close();raise

    def _edge_deadline(self,edge,access,started):
        """Convert server-clock edge token expiry to local monotonic time (immune to Windows clock skew)."""
        exp=edge.get('expires_at')
        if not isinstance(exp,(int,float)):
            return 0.0
        server_time=access.get('server_time') if isinstance(access,dict) else None
        if isinstance(server_time,(int,float)):
            return started+max(0.0,float(exp)-float(server_time))
        return self.clock()+max(0.0,float(exp)-time.time())

    def _connected_peer_ip(self,url):
        try:
            with self._client_lock:
                conn=getattr(self.client,'connection',None)
                sock=getattr(conn,'sock',None) if conn is not None else None
                if sock is None:
                    return None
                parsed=urlsplit(url)
                if getattr(conn,'host',None)!=parsed.hostname or getattr(conn,'port',None)!=_default_port(parsed):
                    return None
                peer=sock.getpeername()
                if isinstance(peer,tuple) and peer and isinstance(peer[0],str):
                    ipaddress.ip_address(peer[0])
                    return peer[0]
        except Exception:
            return None
        return None

    def _background_probe(self,url,*,ip_override=None,headers=None):
        if self._hb_stop.is_set():
            return None,None
        if self._probe_fn is not _probe_health:
            return self._probe_fn(url,headers=headers) if headers else self._probe_fn(url)
        return _probe_health(url,stop=self._hb_stop,ip_override=ip_override,headers=headers)

    @staticmethod
    def _advertised_edge_urls(edge):
        urls=[]
        if isinstance(edge,dict):
            raw=edge.get('urls')
            if isinstance(raw,(list,tuple)):
                for u in raw:
                    if isinstance(u,str) and u.strip():
                        nu=u.strip().rstrip('/')
                        if nu not in urls:
                            urls.append(nu)
            u0=edge.get('url')
            if isinstance(u0,str) and u0.strip():
                nu0=u0.strip().rstrip('/')
                if nu0 not in urls:
                    urls.insert(0,nu0)
        return frozenset(urls)

    def _report_anonymous_ping(self,primary_url,samples):
        """Send strictly anonymous server-latency samples (region + ms only; no user/device/license/IP)
        to help choose where to add new game servers. Best-effort, non-blocking, never affects gameplay."""
        if not primary_url or not samples or self._probe_fn is not None:
            return
        payload=json.dumps({'ms':samples},separators=(',',':')).encode('utf-8')
        url=primary_url.rstrip('/')+'/v1/telemetry/ping'
        def _send():
            try:
                req=urllib.request.Request(
                    url,
                    data=payload,
                    headers={'Content-Type':'application/json'},
                    method='POST',
                )
                with urllib.request.urlopen(req,timeout=3.0) as resp:
                    resp.read(64)
            except Exception:
                pass
        threading.Thread(target=_send,name='royalemind-anon-ping',daemon=True).start()

    def _maybe_enable_edge(self,edge,access=None,started=None,*,probe_gen=None):
        if self._hb_stop.is_set():
            return
        edge_urls=list(self._advertised_edge_urls(edge))
        if not edge_urls:
            return
        primary_url=(self.client.config or {}).get('service_url') if isinstance(getattr(self.client,'config',None),dict) else None
        if not primary_url:
            return
        # Access tiers: the player's region. North America West (na) plays on the key server itself (no edge). North
        # America East (iad) uses only an advertised edge whose /health answers region iad (the Ashburn edge, its own
        # address, so no fly-prefer-region) and keeps it even when the key server answers faster. A chosen Fly region
        # is asked for with fly-prefer-region and kept even when the key server answers faster.
        # Only for a free licence (the server's access answer says free=True; unknown means paid) and only against a key
        # server with access tiers: otherwise exactly 0.5.129 (no header, the speed check decides). A region saved while
        # the key was free is ignored after an upgrade to a paid key.
        free=(access.get('free') is True) if isinstance(access,dict) else self._licence_free
        chosen=effective_region(primary_url) if free else None
        if chosen==NA:
            return
        east=(chosen==NA_EAST)
        prefer=chosen if chosen in EDGE_REGIONS else None
        prefer_headers={'fly-prefer-region':prefer} if prefer else None
        edge_results=[]
        if self._edge_probe_thread is not None:
            mac_ms,_=self._background_probe(primary_url,ip_override=self._connected_peer_ip(primary_url))
            for eu in edge_urls:
                if self._hb_stop.is_set():
                    return
                edge_results.append((eu,*self._background_probe(eu,headers=prefer_headers)))
        else:
            with ThreadPoolExecutor(max_workers=1+len(edge_urls)) as pool:
                f_mac=pool.submit(self._probe_fn,primary_url)
                f_edges=[(eu,pool.submit(self._probe_fn,eu,headers=prefer_headers) if prefer_headers else pool.submit(self._probe_fn,eu)) for eu in edge_urls]
                mac_ms,_=f_mac.result()
                for eu,fut in f_edges:
                    edge_results.append((eu,*fut.result()))
        if self._hb_stop.is_set():
            return
        # Collect strictly anonymous region -> ms telemetry (no user/device/license info)
        anon_samples={}
        if mac_ms is not None:
            anon_samples['main']=round(float(mac_ms),1)
        best=None
        for eu,ems,ehealth in edge_results:
            if ems is None or not isinstance(ehealth,dict):
                continue
            region=str(ehealth.get('region') or 'edge')
            if region not in anon_samples or ems<anon_samples[region]:
                anon_samples[region]=round(float(ems),1)
            if east and region!=NA_EAST:
                continue
            rel=ehealth.get('model_release') or {}
            if (rel.get('checkpoint_sha256')!=self.manifest['checkpoint_sha256']
                    or rel.get('onnx_sha256')!=self.manifest['onnx_sha256']):
                continue
            if best is None or ems<best[1]:
                best=(eu,ems,ehealth)
        if anon_samples:
            self._report_anonymous_ping(primary_url,anon_samples)
        if best is None:
            return
        edge_url,edge_ms,edge_health=best
        if not prefer and not east and mac_ms is not None and edge_ms>=mac_ms-EDGE_WIN_MARGIN_MS:
            return
        device=self.client.credentials()['device']
        region=str(edge_health.get('region') or 'edge')
        # With a chosen region, a machine in any other region is never kept as the sticky preference.
        client=_EdgeClient(edge_url,device,home_region=prefer or (NA_EAST if east else edge_health.get('region')),prefer_region=prefer)
        exp=self._edge_deadline(edge,access,self.clock() if started is None else started)
        packed='packed-v1' in (edge_health.get('infer_encoding') or ())
        with self._edge_lock:
            if (self._hb_stop.is_set()
                    or (probe_gen is not None and (self._edge_generation!=probe_gen or edge_url not in self._edge_allowed_urls))):
                client.close()
                return
            self._edge_client=client
            self._edge_token=str(edge['token'])
            self._edge_expires_at=exp
            self._edge_url=edge_url
            self._edge_region=region
            note_edge_region(edge_health.get('region'))     # queue v2: the free queue's region (fra/gru/sin only)
            self.packed_infer=packed
            self.manifest['inference_location']=f'edge-{region}'
            self._hb_thread=threading.Thread(target=self._heartbeat_loop,name='royalemind-edge-hb',daemon=True)
            self._hb_thread.start()

    def _disable_edge_locked(self,reason='withdrawn'):
        old=self._edge_client
        self._edge_off_reason=reason
        self._last_edge_url=self._edge_url
        self._edge_client=None
        self._edge_token=None
        self._edge_expires_at=0.0
        self._edge_url=None
        self._edge_region=None
        note_edge_region(None)                          # no edge serves this player now: free turns omit the region
        self.packed_infer=self._primary_packed
        self.manifest['inference_location']='owner-server'
        return old

    def _refresh_edge_token(self,edge,access,started):
        """Bind refreshed edge credentials to the exact edge URL initially probed; fall back to primary
        if the server switched endpoints or withdrew edge inference (and cancel any pending probe).
        An edge turned off only for a missing token is probed again once a token for the same URL comes back."""
        old=None
        reprobe=None
        # Only a licence the server calls free (access.free is True) may get its edge back; anything else, an answer
        # without the field included, counts as paid and behaves exactly as 0.5.129 (withdrawn for the session).
        free=isinstance(access,dict) and access.get('free') is True
        with self._edge_lock:
            if not isinstance(edge,dict) or not edge.get('token'):
                self._edge_generation+=1
                self._edge_allowed_urls=frozenset()
                if self._edge_client is not None:
                    # Free: only the token is missing, it may come back. Paid: withdrawn, as in 0.5.129.
                    old=self._disable_edge_locked('no_token' if free else 'withdrawn')
                elif free and self._edge_off_reason is None and self._last_edge_url:
                    self._edge_off_reason='no_token'               # a re-probe in flight is discarded: stay eligible
                elif not free:
                    self._edge_off_reason='withdrawn'
            else:
                adv_urls=self._advertised_edge_urls(edge)
                if (not adv_urls
                        or (self._edge_allowed_urls and adv_urls!=self._edge_allowed_urls)
                        or (self._edge_url is not None and self._edge_url not in adv_urls)):
                    self._edge_generation+=1
                    self._edge_allowed_urls=adv_urls
                    if self._edge_client is not None:
                        old=self._disable_edge_locked()
                elif self._edge_client is not None:
                    self._edge_token=str(edge['token'])
                    self._edge_expires_at=self._edge_deadline(edge,access,started)
                elif not free:
                    self._edge_off_reason='withdrawn'              # paid: 0.5.129 never brings an edge back
                elif (self._edge_off_reason=='no_token' and self._probe_edge and not self._hb_stop.is_set()
                        and self._last_edge_url in adv_urls and self.clock()>=self._edge_retry_at):
                    # The token is back (a place in fra/gru/sin again): probe the same edge once, in the background so
                    # the matchmaking tap is never held up; later decisions use it once the start checks pass.
                    self._edge_off_reason=None
                    self._edge_allowed_urls=adv_urls
                    reprobe=(copy.deepcopy(edge),copy.deepcopy(access),started,self._edge_generation)
        if reprobe is not None:
            self._start_edge_reprobe(*reprobe)
        if old is not None:
            if hasattr(old,'retire'):
                old.retire()
            else:
                old.close()

    def _start_edge_reprobe(self,edge,access,started,probe_gen):
        def run():
            try:
                self._maybe_enable_edge(edge,access,started,probe_gen=probe_gen)
            except Exception:
                pass
            finally:
                with self._edge_lock:
                    # Not enabled and nothing newer arrived meanwhile: try again after the cooldown, on a later token.
                    if (self._edge_client is None and self._edge_generation==probe_gen and self._edge_off_reason is None
                            and not self._hb_stop.is_set()):
                        self._edge_off_reason='no_token'
                        self._edge_retry_at=self.clock()+EDGE_REPROBE_COOLDOWN_SECONDS
        thread=threading.Thread(target=run,name='royalemind-edge-reprobe',daemon=True)
        self._edge_reprobe_thread=thread
        thread.start()

    def _heartbeat_once(self):
        tick=self._last_tick
        body=dict(product=self.client.config['product'])
        if isinstance(tick,int) and 0<=tick<100000:
            body['tick']=tick
        started=self.clock()
        with self._client_lock:
            res=self.client.request('POST','/v1/edge/heartbeat',body)
            self.client.accept(res['access'],started)
            self._last_verified_at=started
        self._refresh_edge_token(res.get('edge'),res.get('access'),started)

    def set_match_active(self,active):
        """Enable edge heartbeats only while a battle is actively running.
        Between matches, keep connections warm without calling /v1/edge/heartbeat so Free Play
        is never billed for lobby/menu/queue time and stale ticks are never reported."""
        with self._hb_cond:
            self._hb_active=bool(active)
            if not active:
                self._last_tick=None
            self._hb_cond.notify_all()
        if not active:
            with self._hb_call_lock:
                pass

    def _heartbeat_loop(self):
        while not self._hb_stop.is_set():
            with self._hb_cond:
                while not self._hb_stop.is_set() and not self._hb_active:
                    self._hb_cond.wait(0.25)
                if self._hb_stop.is_set():
                    return
            with self._edge_lock:
                # Only the heartbeat thread of the current edge sends: one that wakes after the edge came back stops.
                if self._edge_client is None or self._hb_thread is not threading.current_thread():
                    return
            with self._hb_call_lock:
                if self._hb_stop.is_set() or not self._hb_active:
                    continue
                try:
                    self._heartbeat_once()
                except AccessError as err:
                    if err.code!='offline':
                        with self._edge_lock:
                            self._hb_error=err
                        return
                except Exception:
                    pass
            with self._edge_lock:
                # An edge that came back starts its own heartbeat thread: an older one stops here.
                if self._edge_client is None or self._hb_thread is not threading.current_thread():
                    return
            with self._hb_cond:
                if self._hb_stop.is_set():
                    return
                if self._hb_active:
                    self._hb_cond.wait(EDGE_HEARTBEAT_SECONDS)

    def _hand(self,obs_arr):
        if not self._hand_index or obs_arr.ndim!=1 or obs_arr.size<=max(self._hand_index):
            return None
        return tuple(int(obs_arr[i]) for i in self._hand_index)

    def _trim_observation(self,obs_arr):
        header_ints=getattr(self,'_header_ints',None)
        entity_ints=getattr(self,'_entity_ints',None)
        count_idx=getattr(self,'_entity_count_index',None)
        if (obs_arr.ndim==1 and isinstance(header_ints,int) and isinstance(entity_ints,int)
                and entity_ints>0 and isinstance(count_idx,int) and 0<=count_idx<obs_arr.size):
            count=int(obs_arr[count_idx])
            if count>=0:
                trim=header_ints+max(1,count)*entity_ints
                if header_ints+entity_ints<=trim<obs_arr.size and not np.any(obs_arr[trim:]):
                    return obs_arr[:trim]
        return obs_arr

    def decide(self,observation,mask):
        with self._edge_lock:
            hb_err=self._hb_error
        if hb_err is not None:
            raise hb_err
        obs_arr=np.asarray(observation)
        mask_arr=np.asarray(mask,dtype=bool)
        if self._tick_index is not None and obs_arr.ndim==1 and obs_arr.size>self._tick_index:
            self._last_tick=int(obs_arr[self._tick_index])
        now=self.clock()
        # When WAIT (action 0) is the only legal move and we recently checked in with the server,
        # avoid blocking the game loop on a network round-trip so we react immediately once a card is affordable.
        if (mask_arr.ndim==1 and mask_arr.size>=1 and bool(mask_arr[0]) and not bool(mask_arr[1:].any())
                and self._last_server_call>0.0 and (now-self._last_server_call)<LOCAL_WAIT_REFRESH_SECONDS):
            self.client.assert_active()
            decision=dict(flat_action=0,kind='WAIT',value=0.0,log_probability=0.0,inference_ms=0.0,
                          model_sha256=self.manifest['checkpoint_sha256'],executed=False,local_wait_skip=True)
            hand=self._hand(obs_arr)
            if hand is not None and hand==self._last_hand and isinstance(self._last_thinking,dict):
                decision['thinking']=copy.deepcopy(self._last_thinking)
            return decision
        started=now
        def payload_for(packed):
            product=self.client.config['product']
            if packed:
                return pack_infer_payload(product,self._trim_observation(obs_arr),mask_arr)
            return dict(product=product,observation=obs_arr.tolist(),mask=mask_arr.astype(int).tolist())

        result=None
        with self._edge_lock:
            edge_client=self._edge_client
            edge_packed=self.packed_infer
            tok=self._edge_token
            exp=self._edge_expires_at
        if edge_client is not None:
            self.client.assert_active()
            if tok and self.clock()<exp-5.0:
                try:
                    result=edge_client.infer(tok,payload_for(edge_packed))
                except AccessError as err:
                    # Seamless failover to primary Mac server if edge is unreachable/expired/mismatching.
                    if err.code not in ('offline','expired','model_release_mismatch','busy'):
                        raise
                    result=None
        if result is None:
            payload=payload_for(self._primary_packed)
            with self._client_lock:
                result=self.client.request('POST','/v1/infer',payload)
                self.client.accept(result['access'],started)
                self._last_verified_at=started
        decision=result['decision'];action=decision.get('flat_action')
        self._last_server_call=self.clock()
        if type(action) is not int or not 0<=action<len(mask_arr) or not mask_arr[action]:raise AccessError('The server returned an illegal action.')
        if decision.get('model_sha256')!=self.manifest['checkpoint_sha256']:raise AccessError('The model changed during play. Stop and start a new session.')
        if result.get('model_onnx_sha256')!=self.manifest['onnx_sha256']:raise AccessError('The server inference graph changed during play. Start a new session.')
        hand=self._hand(obs_arr)
        if hand is not None and isinstance(decision.get('thinking'),dict):
            self._last_hand=hand
            self._last_thinking=copy.deepcopy(decision['thinking'])
        return decision

    def _validate_model_data(self,data):
        metadata=data['metadata']
        manifest=data['manifest']
        metadata_json=data.get('metadata_json') or json.dumps(metadata)
        if (json.loads(metadata_json)!=metadata or
                hashlib.sha256(metadata_json.encode('utf-8')).hexdigest()!=manifest.get('metadata_sha256')):
            raise AccessError('The server model metadata failed its integrity check.','model_release_mismatch')
        if (manifest.get('checkpoint_sha256')!=self._expected['checkpoint_sha256']
                or manifest.get('onnx_sha256')!=self._expected['onnx_sha256']
                or metadata!=self._expected['metadata']):
            raise AccessError('LarryZero has a newer model than this copy of RoyaleMind. Open Settings, press Update now under Updates, then start again.','model_release_mismatch')
        expected_rule=self._expected['play_rule']
        if any(manifest.get('play_rule',{}).get(k)!=expected_rule.get(k) for k in ('act_threshold','no_leak','card_tile')):
            raise AccessError('The server play rule differs from the approved model.','model_release_mismatch')
        return metadata,manifest,metadata_json

    def verify_active(self,*,max_age=0.0,check_model=False,new_match=False):
        """Fresh server-side license (and optionally model-release) check on the warm keep-alive connection.
        new_match: the check just before a matchmaking tap. It always reaches the server and tells it so,
        and a server that is updating answers AccessError code 'draining' (docs/DRAIN.md)."""
        self.assert_active()
        now=self.clock()
        if not new_match and max_age>0.0 and self._last_verified_at>0.0 and (now-self._last_verified_at)<max_age:
            return
        started=self.clock()
        model_data=None
        with self._client_lock:
            if check_model or new_match:
                model_data=self.client.request('GET','/v1/model?intent=match' if new_match else '/v1/model')
                self.client.accept(model_data['access'],started)
                self._validate_model_data(model_data)
            else:
                self.client.status()
            self._last_verified_at=self.clock()
        if model_data is not None:
            self._refresh_edge_token(model_data.get('edge'),model_data.get('access'),started)
        self.assert_active()

    def assert_active(self):
        with self._edge_lock:
            hb_err=self._hb_error
        if hb_err is not None:
            raise hb_err
        self.client.assert_active()

    def release(self):
        self._hb_stop.set()
        with self._hb_cond:
            self._hb_active=False
            self._hb_cond.notify_all()
        for probe_thread in (getattr(self,'_edge_probe_thread',None),getattr(self,'_edge_reprobe_thread',None)):
            if probe_thread is not None and probe_thread.is_alive():
                probe_thread.join(timeout=0.5)
        with self._edge_lock:
            hb_thread=self._hb_thread
            edge_client=self._edge_client
            self._edge_client=None
            if edge_client is not None:
                note_edge_region(None)                  # torn down: the next policy reports its own edge, if any
        if hb_thread is not None and hb_thread.is_alive():
            hb_thread.join(timeout=1.0)
        if edge_client is not None:
            edge_client.close()
        with self._client_lock:
            self.client.release()
