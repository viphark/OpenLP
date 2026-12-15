"""The Mac updater's helper: swaps the installed app for the downloaded one once the app has closed."""
import subprocess
import threading
from pathlib import Path

SWAP = Path(__file__).resolve().parent.parent / 'desktop' / 'src' / 'swap.sh'


def _app(folder, version):
    (folder / 'Contents' / 'MacOS').mkdir(parents=True)
    (folder / 'Contents' / 'version').write_text(version)
    return folder


def _run(old, new, pid='999999'):
    return subprocess.run(['/bin/bash', str(SWAP), pid, str(old), str(new), '0'], timeout=30)


def test_swaps_new_version_in(tmp_path):
    old = _app(tmp_path / 'Applications' / 'Abundant Life Live.app', '0.2.1')
    new = _app(tmp_path / 'update' / 'app' / 'Abundant Life Live.app', '0.2.2')
    assert _run(old, new).returncode == 0
    assert (old / 'Contents' / 'version').read_text() == '0.2.2'
    assert not new.exists()
    assert not Path(str(old) + '.previous').exists()


def test_waits_for_the_app_to_close(tmp_path):
    old = _app(tmp_path / 'A.app', 'old')
    new = _app(tmp_path / 'u' / 'A.app', 'new')
    running = subprocess.Popen(['sleep', '2'])
    threading.Thread(target=running.wait, daemon=True).start()  # reaped when it ends, like a real app
    assert _run(old, new, str(running.pid)).returncode == 0
    assert running.poll() is not None  # it only swapped after the app had gone
    assert (old / 'Contents' / 'version').read_text() == 'new'


def test_keeps_old_app_without_a_download(tmp_path):
    old = _app(tmp_path / 'A.app', 'old')
    assert _run(old, tmp_path / 'missing.app').returncode == 1
    assert (old / 'Contents' / 'version').read_text() == 'old'
