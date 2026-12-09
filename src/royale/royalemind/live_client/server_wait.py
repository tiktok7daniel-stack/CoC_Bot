"""Wait out a LarryZero server update between matches (docs/DRAIN.md).

The check just before a matchmaking tap can answer 'draining' (the server is finishing the matches in
progress before it switches models) or 'model_release_mismatch' (the server runs a model this copy of
the app is not pinned to). Neither is an error to show: the app presses nothing, says it is waiting,
polls the server's /health every POLL_SECONDS and retries the check when the server is back on the
app's model. The desktop runs its update check while the session reports this wait.

A server that is up, not draining, and on another model (or refusing the app's play rule) will not
come back to this copy's model: the app needs its own update. The wait then says so with the usual
"newer model" text and ends the session after UPDATE_LIMIT_SECONDS.

This runs only before a match: a match in progress never reaches it.
"""
import time
from .access_client import AccessError

WAIT_CODES = frozenset({'draining', 'model_release_mismatch'})
POLL_SECONDS = 15.0
UPDATE_LIMIT_SECONDS = 600.0
PHASE = 'Waiting for update'
NOTE = 'LarryZero is updating, back shortly.'
NEWER_MODEL = ('LarryZero has a newer model than this copy of RoyaleMind. Open Settings, press Update now under '
               'Updates, then start again.')


def server_state(health, expected):
    """'ready' (back on the app's model), 'newer' (up, not draining, on another model) or 'updating'."""
    if not isinstance(health, dict) or health.get('ok') is not True or health.get('draining') is True:
        return 'updating'
    release = health.get('model_release')
    if not isinstance(release, dict) or not isinstance(expected, dict):
        return 'updating'
    if (release.get('checkpoint_sha256') == expected.get('checkpoint_sha256')
            and release.get('onnx_sha256') == expected.get('onnx_sha256')):
        return 'ready'
    return 'newer'


def server_ready(health, expected):
    """True when /health says the server is not draining and runs the app's own model."""
    return server_state(health, expected) == 'ready'


def wait_for_server(check, *, health, expected, on_wait, on_resume, stop_reason, on_update_needed=None,
                    sleep=None, clock=None, poll=None, update_limit=None):
    """Run check(); while it answers a server update, wait and retry, then return its result.

    health() returns the server's /health answer (None when unreachable); expected is the app's
    pinned model. on_wait(error) runs once when the wait begins, on_resume() once when it ends, and
    on_update_needed(text) each time the server turns out to need a newer app. That state lasting
    update_limit seconds raises AccessError(NEWER_MODEL, 'model_release_mismatch'). stop_reason() is
    polled about twice a second: a stop request raises ValueError(reason).
    """
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    poll = POLL_SECONDS if poll is None else poll
    update_limit = UPDATE_LIMIT_SECONDS if update_limit is None else update_limit
    waiting, newer_since, state = False, None, None

    def newer():
        nonlocal newer_since
        if newer_since is None:
            newer_since = clock()
            if on_update_needed is not None:
                on_update_needed(NEWER_MODEL)
        if clock() - newer_since >= update_limit:
            raise AccessError(NEWER_MODEL, 'model_release_mismatch')

    while True:
        try:
            result = check()
        except AccessError as error:
            if error.code not in WAIT_CODES:
                raise
            if not waiting:
                waiting = True
                on_wait(error)
            if state == 'ready' and error.code == 'model_release_mismatch':
                newer()            # same model files, still refused: the play rule or metadata differs
        else:
            if waiting:
                on_resume()
            return result
        while True:
            deadline = clock() + poll
            while True:
                stop = stop_reason()
                if stop:
                    raise ValueError(stop)
                left = deadline - clock()
                if left <= 0:
                    break
                sleep(min(.5, left))
            try:
                answer = health()
            except Exception:
                answer = None
            state = server_state(answer, expected)
            if state == 'ready':
                break
            if state == 'newer':
                newer()
            else:
                newer_since = None     # updating again: the newer-model clock starts over


def health_reader(service_url, probe=None):
    """A /health reader for wait_for_server on the app's own service URL."""
    if probe is None:
        from .remote_policy import _probe_health as probe

    def read():
        _, data = probe(service_url, timeout=3.0, wake_timeout=5.0)
        return data
    return read
