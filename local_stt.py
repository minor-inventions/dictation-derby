"""Run a trusted, user-configured local recognizer on one anonymous WAV."""
import os
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
import time

import human
import model_contract
import reports

AUDIO = '{audio}'
MAX_STDOUT = 16 * 1024


def check_command(argv, *, audio=True):
    if (not isinstance(argv, list) or not argv
            or not all(isinstance(arg, str) and '\0' not in arg for arg in argv)):
        raise ValueError('Each local command needs a nonempty argument array.')
    if not audio and any(AUDIO in arg for arg in argv):
        raise ValueError('Cleanup commands receive text on stdin. Remove {audio}.')
    if audio and (argv.count(AUDIO) != 1 or any(AUDIO in arg and arg != AUDIO for arg in argv)):
        raise ValueError('Each local command needs an argument array with exactly one {audio} argument.')
    for arg in argv:
        arg.encode('utf-8')
    path = Path(argv[0])
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError('Use an absolute path to a local executable.')


def load(path, *, audio=True):
    """Only the explicit local configuration is executable. Never call this on reports."""
    try:
        models = reports.loads(human._read(Path(path), 64 * 1024))
    except (OSError, ValueError):
        raise ValueError('Expected a local JSON config up to 64 KiB with unique model names.') from None
    if not isinstance(models, dict) or not models or not all(map(model_contract.local_name, models)):
        raise ValueError('Expected a nonempty mapping of local model IDs to commands.')
    try:
        for argv in models.values():
            check_command(argv, audio=audio)
    except (OSError, UnicodeError):
        raise ValueError('Invalid local command. Check the executable path and arguments.') from None
    return models


def _capture(proc, deadline):
    # No unbounded communicate() buffer. A child may keep stdout open after
    # the leader exits, or close it early and keep running. Bound both waits.
    raw = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise TimeoutError
            chunk = os.read(proc.stdout.fileno(), MAX_STDOUT + 1 - len(raw))
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > MAX_STDOUT:
                raise ValueError('Local transcript exceeds 16 KiB.')
    code = proc.wait(timeout=max(0, deadline - time.monotonic()))
    if code:
        raise ValueError('Local recognizer failed.')
    return raw


def run_command(argv, folder, timeout, *, stdin=subprocess.DEVNULL):
    # Limit incidental access to credentials, configuration and persistent caches.
    # The command still has the user's permissions and must be trusted.
    env = dict(PATH=os.defpath, HOME=folder, TMPDIR=folder, PYTHONUTF8='1')
    start = time.monotonic()
    with subprocess.Popen(argv, cwd=folder, env=env, start_new_session=True,
                          stdin=stdin, stderr=subprocess.DEVNULL,
                          stdout=subprocess.PIPE) as proc:
        try:
            raw = _capture(proc, start + timeout)
            elapsed = time.monotonic() - start
        finally:
            # Do this before Popen.__exit__ waits, including on Ctrl-C. Do not
            # poll or reap the leader first, so its group ID cannot be reused.
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    if elapsed > timeout:
        raise TimeoutError
    text = raw.decode('utf-8')
    if text.endswith('\n'):
        text = text[:-1].removesuffix('\r')
    if not text.strip() or '\0' in text:
        raise ValueError('Local recognizer must return a nonblank transcript without NULs.')
    return dict(text=text, elapsed_ms=elapsed * 1000)


def transcribe(argv, wav, *, timeout):
    """Run one cold file trial. The runner supplies previously verified audio bytes."""
    if not model_contract.number(timeout, model_contract.MAX_TIMEOUT, 'timeout'):
        raise ValueError('Use a positive timeout.')
    if not isinstance(wav, bytes) or not wav:
        raise ValueError('Expected WAV bytes.')
    try:
        check_command(argv)
        with tempfile.TemporaryDirectory() as tmp:
            folder = str(Path(tmp).resolve())
            audio = Path(folder) / 'audio.wav'
            human._write(audio, wav)
            command = [str(audio) if arg == AUDIO else arg for arg in argv]
            return run_command(command, folder, timeout)
    except (TimeoutError, subprocess.TimeoutExpired):
        raise TimeoutError('Local recognizer timed out.') from None
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise ValueError('Local transcription failed. Check the executable and UTF-8 output.') from None
