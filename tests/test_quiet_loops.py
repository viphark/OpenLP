"""Remotes (Abundant Life Live, phones) changing slides keep OpenLP behind for a moment (no OpenLP needed)."""
import time

from sunday_prep.lib import quiet_loops


def test_quiet_after_a_remote_action():
    quiet_loops._state['quiet_until'] = 0.0
    assert not quiet_loops._quiet()
    quiet_loops.quiet_for(0.2)
    assert quiet_loops._quiet()
    time.sleep(0.25)
    assert not quiet_loops._quiet()


def test_quiet_while_looping():
    quiet_loops._state['auto_advancing'] = True
    try:
        assert quiet_loops._quiet()
    finally:
        quiet_loops._state['auto_advancing'] = False
