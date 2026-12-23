"""One local Soloist receiver for the lifetime of a playback-enabled server."""

import logging
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

from .auth import SpotifyError
from .transport import connection, data_directory

log = logging.getLogger(__name__)
EXECUTABLE = Path("build/soloist") / ("soloist.exe" if sys.platform == "win32" else "soloist")
DEVICE_NAME = "Behavior Controller"


def _listening():
    # The socket is available before pairing. Never activate an existing device.
    try:
        with connection():
            return True
    except SpotifyError:
        return False


def _start():
    if _listening():
        return None
    if not EXECUTABLE.is_file():
        log.warning("Music playback unavailable. Install Spotify Soloist at %s.", EXECUTABLE)
        return None

    executable = str(EXECUTABLE.resolve())
    directory = ["--data-dir", str(data_directory())]
    # A manually started receiver may own the directory without exposing a
    # WebSocket. Only ctl's explicit 'not running' result permits a launch.
    background = {
        "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
        "creationflags": subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        "start_new_session": sys.platform != "win32",
    }
    status = subprocess.run([executable, "ctl", "status", *directory], timeout=3, check=False, **background)
    if status.returncode != 2:
        log.warning("Cannot confirm Soloist is stopped. Check its local WebSocket and data directory.")
        return None

    return subprocess.Popen(
        [executable, "--device-name", DEVICE_NAME, "--ws", "127.0.0.1:0",
         "--integrator-name", "behavior_controllers", *directory],
        **background,
    )


def _wait_for_receiver(process):
    deadline = monotonic() + 5
    while not _listening():
        if monotonic() >= deadline:
            log.warning("Soloist is still starting. Check the local receiver if playback fails.")
            return
        try:
            code = process.wait(timeout=.1)
        except subprocess.TimeoutExpired:
            continue
        log.warning("Soloist exited with code %s. Check the installed build and saved Soloist API key.", code)
        return


@contextmanager
def manage_receiver():
    """Music setup is optional. Only stop a process launched by this controller."""
    process = None
    try:
        try:
            process = _start()
            if process is not None:
                _wait_for_receiver(process)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("Could not start Spotify Soloist: %s", exc)
        yield
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
