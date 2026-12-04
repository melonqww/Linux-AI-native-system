import os
import stat
import struct
import time
import unittest
from pathlib import Path
from unittest import mock

from ai_native_security import ClamdUnixSocketDetector
from ai_native_security.detectors import DetectorError


class _FakeSocket:
    def __init__(self, reply: bytes, *, uid: int = 123) -> None:
        self.reply = [reply]
        self.uid = uid
        self.sent: list[bytes] = []
        self.timeout: float | None = None
        self.connected_to: str | None = None
        self.closed = False

    def settimeout(self, value: float) -> None:
        self.timeout = value

    def connect(self, value: str) -> None:
        self.connected_to = value

    def getsockopt(self, _level: int, _option: int, _length: int) -> bytes:
        return struct.pack("3i", 10, self.uid, 20)

    def sendall(self, value: bytes) -> None:
        self.sent.append(value)

    def recv(self, _size: int) -> bytes:
        return self.reply.pop(0) if self.reply else b""

    def close(self) -> None:
        self.closed = True


class ClamdUnixSocketDetectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path("C:/run/clamd.sock")

    def _begin(self, fake: _FakeSocket):
        detector = ClamdUnixSocketDetector(
            socket_path=self.path,
            expected_peer_uids=frozenset({123}),
        )
        socket_metadata = os.stat_result((stat.S_IFSOCK, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        return detector, fake, mock.patch.multiple(
            "ai_native_security.detectors.socket",
            AF_UNIX=1,
            SO_PEERCRED=17,
            socket=mock.Mock(return_value=fake),
            create=True,
        ), mock.patch.object(type(self.path), "lstat", return_value=socket_metadata), mock.patch.object(
            type(self.path), "is_symlink", return_value=False
        )

    def test_instream_clean_reply_uses_bounded_binary_framing(self) -> None:
        detector, fake, socket_patch, lstat_patch, link_patch = self._begin(
            _FakeSocket(b"stream: OK\x00")
        )
        with socket_patch, lstat_patch, link_patch:
            session = detector.begin(time.monotonic() + 5)
            session.feed(b"sample")
            result = session.finish()

        self.assertEqual(result, ())
        self.assertEqual(fake.sent[0], b"zINSTREAM\x00")
        self.assertEqual(fake.sent[1], struct.pack(">I", 6))
        self.assertEqual(fake.sent[2], b"sample")
        self.assertEqual(fake.sent[3], struct.pack(">I", 0))
        self.assertTrue(fake.closed)

    def test_found_reply_is_normalized_without_returning_raw_protocol(self) -> None:
        detector, fake, socket_patch, lstat_patch, link_patch = self._begin(
            _FakeSocket(b"stream: Eicar-Test-Signature FOUND\x00")
        )
        with socket_patch, lstat_patch, link_patch:
            session = detector.begin(time.monotonic() + 5)
            session.feed(b"sample")
            result = session.finish()

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].detector, "clamd")
        self.assertEqual(result[0].rule_id, "Eicar-Test-Signature")
        self.assertEqual(result[0].classification, "malware")

    def test_untrusted_signature_text_is_replaced_with_stable_digest(self) -> None:
        detector, _fake, socket_patch, lstat_patch, link_patch = self._begin(
            _FakeSocket(b"stream: unsafe name with spaces FOUND\x00")
        )
        with socket_patch, lstat_patch, link_patch:
            session = detector.begin(time.monotonic() + 5)
            session.feed(b"sample")
            result = session.finish()

        self.assertRegex(result[0].rule_id, r"^clamd-[0-9a-f]{24}$")
        self.assertNotIn("unsafe name", result[0].rule_id)

    def test_wrong_peer_uid_is_rejected_before_stream_command(self) -> None:
        detector, fake, socket_patch, lstat_patch, link_patch = self._begin(
            _FakeSocket(b"stream: OK\x00", uid=999)
        )
        with socket_patch, lstat_patch, link_patch:
            with self.assertRaisesRegex(DetectorError, "detector_identity_rejected"):
                detector.begin(time.monotonic() + 5)

        self.assertEqual(fake.sent, [])
        self.assertTrue(fake.closed)

    def test_malformed_or_oversized_reply_fails_closed(self) -> None:
        for reply in (b"unexpected\x00", b"x" * 129):
            with self.subTest(reply_length=len(reply)):
                fake = _FakeSocket(reply)
                detector = ClamdUnixSocketDetector(
                    socket_path=self.path,
                    expected_peer_uids=frozenset({123}),
                    max_reply_bytes=128,
                )
                socket_metadata = os.stat_result(
                    (stat.S_IFSOCK, 0, 0, 0, 0, 0, 0, 0, 0, 0)
                )
                with mock.patch.multiple(
                    "ai_native_security.detectors.socket",
                    AF_UNIX=1,
                    SO_PEERCRED=17,
                    socket=mock.Mock(return_value=fake),
                    create=True,
                ), mock.patch.object(
                    type(self.path), "lstat", return_value=socket_metadata
                ), mock.patch.object(type(self.path), "is_symlink", return_value=False):
                    session = detector.begin(time.monotonic() + 5)
                    session.feed(b"sample")
                    with self.assertRaisesRegex(
                        DetectorError, "detector_protocol_error"
                    ):
                        session.finish()

    def test_health_probes_ping_and_version_with_authenticated_peers(self) -> None:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        version = now.strftime("ClamAV 1.4.2/12345/%a %b %d %H:%M:%S %Y").encode() + b"\x00"
        ping, reply = _FakeSocket(b"PONG\x00"), _FakeSocket(version)
        detector, _, socket_patch, lstat_patch, link_patch = self._begin(ping)
        with socket_patch, lstat_patch, link_patch:
            with mock.patch("ai_native_security.detectors.socket.socket", side_effect=[ping, reply]):
                health = detector.health()
        self.assertEqual(health["state"], "available")
        self.assertEqual(health["version"], "1.4.2")
        self.assertEqual(health["signature_version"], "12345")
        self.assertEqual(health["signature_date"], now.date().isoformat())
        self.assertEqual(health["signature_state"], "recent")
        self.assertEqual(ping.sent, [b"zPING\x00"])
        self.assertEqual(reply.sent, [b"zVERSION\x00"])
        self.assertTrue(ping.closed and reply.closed)

    def test_health_rejects_untrusted_and_bad_protocol(self) -> None:
        for reply, uid, reason in [(b"PONG\x00", 999, "detector_identity_rejected"),
                                   (b"bad\x00", 123, "detector_protocol_error"),
                                   (b"x" * 5000, 123, "detector_protocol_error")]:
            with self.subTest(reason=reason, length=len(reply)):
                fake = _FakeSocket(reply, uid=uid)
                detector, _, socket_patch, lstat_patch, link_patch = self._begin(fake)
                with socket_patch, lstat_patch, link_patch:
                    health = detector.health()
                self.assertEqual(health["state"], "unknown")
                self.assertEqual(health["reason_code"], reason)
                self.assertTrue(fake.closed)
                if uid == 999:
                    self.assertEqual(fake.sent, [])

    def test_health_rejects_malformed_version_without_exposing_it(self) -> None:
        ping, reply = _FakeSocket(b"PONG\x00"), _FakeSocket(b"/private/path\x00")
        detector, _, socket_patch, lstat_patch, link_patch = self._begin(ping)
        with socket_patch, lstat_patch, link_patch, mock.patch("ai_native_security.detectors.socket.socket", side_effect=[ping, reply]):
            health = detector.health()
        self.assertEqual(health["reason_code"], "detector_protocol_error")
        self.assertIsNone(health["version"])
        self.assertNotIn("private", repr(health))

    def test_health_timeout_and_unavailable_are_normalized(self) -> None:
        fake = _FakeSocket(b"")
        detector, _, socket_patch, lstat_patch, link_patch = self._begin(fake)
        with socket_patch, lstat_patch, link_patch, mock.patch.object(fake, "recv", side_effect=TimeoutError()):
            self.assertEqual(detector.health()["reason_code"], "detector_timeout")
        with socket_patch, lstat_patch, link_patch, mock.patch.object(fake, "connect", side_effect=ConnectionRefusedError()):
            self.assertEqual(detector.health()["state"], "unavailable")

    def test_version_dates_are_validated_and_staleness_is_explicit(self) -> None:
        for version, expected_date, expected_state in [
            (b"ClamAV 1.4.2/123/Mon Jan 01 00:00:00 2024\x00", "2024-01-01", "stale"),
            (b"ClamAV 1.4.2/123/Fri Jan 01 00:00:00 2100\x00", "2100-01-01", "unknown"),
            (b"ClamAV 1.4.2/123/Mon Feb 31 00:00:00 2024\x00", None, "unknown"),
            (b"ClamAV 1.4.2\x00", None, "unknown"),
        ]:
            with self.subTest(version=version):
                ping, reply = _FakeSocket(b"PONG\x00"), _FakeSocket(version)
                detector, _, socket_patch, lstat_patch, link_patch = self._begin(ping)
                with socket_patch, lstat_patch, link_patch, mock.patch("ai_native_security.detectors.socket.socket", side_effect=[ping, reply]):
                    health = detector.health()
                self.assertEqual(health["state"], "available")
                self.assertEqual(health["signature_date"], expected_date)
                self.assertEqual(health["signature_state"], expected_state)

    def test_health_uses_injected_clock_and_custom_freshness_threshold(self) -> None:
        from datetime import datetime, timezone
        ping = _FakeSocket(b"PONG\x00")
        reply = _FakeSocket(b"ClamAV 1.4.2/123/Mon Jan 01 12:00:00 2024\x00")
        detector, _, socket_patch, lstat_patch, link_patch = self._begin(ping)
        from dataclasses import replace
        detector = replace(detector, signature_max_age_days=1,
                           now_fn=lambda: datetime(2024, 1, 2, 13, tzinfo=timezone.utc))
        with socket_patch, lstat_patch, link_patch, mock.patch("ai_native_security.detectors.socket.socket", side_effect=[ping, reply]):
            self.assertEqual(detector.health()["signature_state"], "stale")
        ping, reply = _FakeSocket(b"PONG\x00"), _FakeSocket(b"ClamAV 1.4.2/123/Mon Jan 01 12:00:00 2024\x00")
        detector = replace(detector, now_fn=lambda: datetime(2024, 1, 1, 11, tzinfo=timezone.utc))
        with socket_patch, lstat_patch, link_patch, mock.patch("ai_native_security.detectors.socket.socket", side_effect=[ping, reply]):
            self.assertEqual(detector.health()["signature_state"], "unknown")

    def test_configuration_requires_absolute_path_and_peer_allowlist(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid_clamd_socket_path"):
            ClamdUnixSocketDetector(Path("relative.sock"), frozenset({123}))
        with self.assertRaisesRegex(ValueError, "invalid_clamd_peer_uids"):
            ClamdUnixSocketDetector(self.path, frozenset())


if __name__ == "__main__":
    unittest.main()
