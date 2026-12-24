"""Poll one physical aiming handle independently of the Studio request loop."""

from threading import Event, Lock, Thread
from time import monotonic

_CONTROLLER_TIMEOUT_S = .1


class AimPlayback:
    """One motor poller, one pending observation and no queue of old destinations."""

    def __init__(self, handle, hz):
        if type(hz) is not int or not 10 <= hz <= 100:
            raise ValueError("Invalid aiming poll rate")
        self.handle = handle
        self.period = 1 / hz
        self.stop = Event()
        self.lock = Lock()
        self.state = {"status": "running"}
        self.pending = None
        self.error = self.cancel_error = None
        self.last_poll = monotonic()
        self.worker = Thread(target=self._run, name="wrist-aim", daemon=True)
        self.worker.start()

    def poll(self):
        with self.lock:
            if self.error:
                raise self.error
            if self.state["status"] == "running":
                self.last_poll = self._check_controller()
            return self.state

    def _check_controller(self):
        now = monotonic()
        if now - self.last_poll > _CONTROLLER_TIMEOUT_S:
            raise TimeoutError("Controller stopped polling wrist aim")
        return now

    def retarget(self, point, stamp):
        with self.lock:
            self.pending = point, stamp

    def cancel(self):
        # The owner must finish any in-flight command and confirm the hold before a loan.
        self.stop.set()
        self.worker.join()
        if self.cancel_error:
            raise self.cancel_error

    def _run(self):
        due = self.last_poll + self.period
        try:
            while not self.stop.wait(max(0., due - monotonic())):
                with self.lock:
                    self._check_controller()
                state = self.handle.poll()
                with self.lock:
                    self.state = state
                    pending, self.pending = self.pending, None
                    if state["status"] == "running":
                        self._check_controller()
                if state["status"] != "running":
                    return
                if pending and not self.stop.is_set():
                    point, stamp = pending
                    if 0 <= monotonic() - stamp <= .25:
                        self.handle.retarget(point)
                due += self.period
                now = monotonic()
                if due <= now:
                    due = now + self.period
        except Exception as exc:  # noqa: BLE001 - surface adapter errors on the controller thread
            with self.lock:
                self.error = exc
        try:
            self.handle.cancel()
        except Exception as exc:
            self.cancel_error = exc
