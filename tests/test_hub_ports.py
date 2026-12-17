"""The hub's choice of a port for a page server. Run: python -m unittest discover -s tests"""
import socket
import unittest

import test_core  # noqa: F401 - sets CUECUT_HOME to a scratch folder before cuecut reads it
from cuecut import hub


class FreePort(unittest.TestCase):
    def test_a_port_another_program_listens_on_locally_is_not_free(self):
        """On Windows a bind to 0.0.0.0 succeeds while 127.0.0.1 is held at the same port; the page server binds
        127.0.0.1, so the hub must not hand that port out."""
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            held.listen()
            p = held.getsockname()[1]
            got = hub.free_port(p, p + 20, set())
            self.assertNotEqual(got, p)
            with socket.socket() as s:  # the port given really can be bound where a page server binds
                s.bind(("127.0.0.1", got))

    def test_taken_ports_are_skipped(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            p = probe.getsockname()[1]
        self.assertNotEqual(hub.free_port(p, p + 20, {p}), p)


if __name__ == "__main__":
    unittest.main()
