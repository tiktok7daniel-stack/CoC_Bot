"""Load the first policy in the background while the observer (host RAM) attaches.

Ownership is explicit. A preload owns the policy it loads until exactly one of these happens:

* ``take()`` succeeds: the caller owns the policy and the preload never touches it again.
* ``cancel()`` is called (attach failed, caller gave up): the preload releases the policy exactly once, right away
  when it is already loaded, or from the worker thread the moment loading finishes. ``cancel()`` never waits for
  the worker, so an abandoned slow load cannot stall the failing caller's thread.
* The loader itself fails: nothing was created, so there is nothing to release. ``take()`` re-raises the error.

The worker is a daemon thread (not a ThreadPoolExecutor) so a late load cannot hold up interpreter exit.
"""
import threading

_PENDING, _TAKEN, _CANCELLED = 'pending', 'taken', 'cancelled'


def host_ram_route(target_mode, observer_mode, mumu_host_ram_fn):
    """True when the first policy may be preloaded: a host-RAM observer (Official PC or MuMu through its VM).

    Screen vision and the rooted ADB observer do not preload: their startup has no long attach to overlap with."""
    if observer_mode not in ('memory', 'vision_shadow'):
        return False
    if target_mode == 'pc':
        return True
    return target_mode == 'mumu' and bool(mumu_host_ram_fn(observer_mode))


def _release(policy):
    release = getattr(policy, 'release', None)
    if callable(release):
        try:
            release()
        except Exception:
            pass


class PolicyPreload:
    def __init__(self, loader, *, name='royalemind-policy-preload'):
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._state = _PENDING
        self._policy = None
        self._error = None
        self._loaded = False
        self._thread = threading.Thread(target=self._work, args=(loader,), name=name, daemon=True)
        self._thread.start()

    def _work(self, loader):
        try:
            policy = loader()
        except BaseException as error:
            with self._lock:
                self._error = error
            self._done.set()
            return
        with self._lock:
            if self._state == _CANCELLED:
                abandoned = policy
            else:
                abandoned = None
                self._policy = policy
                self._loaded = True
        if abandoned is not None:
            _release(abandoned)     # cancelled while loading: the worker owns it and releases it, once
        self._done.set()

    def take(self):
        """Wait for the load and take ownership of the policy; re-raises the loader's error. Callable once."""
        self._done.wait()
        with self._lock:
            if self._state != _PENDING:
                raise RuntimeError('The preloaded policy was already ' + self._state + '.')
            self._state = _TAKEN
            error, policy = self._error, self._policy
            self._policy = None
        if error is not None:
            raise error
        return policy

    def cancel(self):
        """Give the policy up: release it now when loaded, otherwise the worker releases it on completion. Never waits."""
        with self._lock:
            if self._state != _PENDING:
                return
            self._state = _CANCELLED
            policy, self._policy = self._policy, None
        if policy is not None:
            _release(policy)

    @property
    def state(self):
        with self._lock:
            return self._state


def discard_init_policy(owner):
    """Run when a constructor fails: cancel any pending preload and release a policy the owner loaded for itself.

    A shared policy (``_policy_owned`` false) belongs to the caller and is never released here. Safe to call twice."""
    preload = getattr(owner, '_policy_preload', None)
    if preload is not None:
        owner._policy_preload = None
        try:
            preload.cancel()
        except Exception:
            pass
    if getattr(owner, '_policy_owned', False):
        owner._policy_owned = False
        _release(getattr(owner, 'policy', None))
