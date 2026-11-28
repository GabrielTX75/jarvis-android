import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from process_guard import (
    ProcessIdentityError,
    get_verified_process,
    identity_from_process,
    is_protected_identity,
    terminate_process_safely,
    verify_process_identity,
)


class FakeProcess:
    def __init__(self, pid=123, name="editor.exe", created_at=1000.0, info=None):
        self.pid = pid
        self._name = name
        self._created_at = created_at
        self.info = info or {}
        self.terminated = False
        self.wait_timeout = None

    def name(self):
        return self._name

    def create_time(self):
        return self._created_at

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        self.wait_timeout = timeout
        return 0


class ProcessGuardTests(unittest.TestCase):
    BLOCKED = {"system", "registry", "lsass.exe", "winlogon.exe"}

    def setUp(self):
        self.listed = FakeProcess()
        self.identity = identity_from_process(self.listed)

    def test_captures_identity_from_process_iter_info(self):
        process = FakeProcess(info={
            "pid": 222, "name": "C:/Windows/editor.exe", "create_time": 2000.5
        })
        identity = identity_from_process(process)
        self.assertEqual(
            (identity.pid, identity.name, identity.created_at),
            (222, "C:/Windows/editor.exe", 2000.5),
        )

    def test_falls_back_to_process_methods(self):
        self.assertEqual(identity_from_process(self.listed), self.identity)

    def test_rejects_incomplete_identity(self):
        with self.assertRaises(ProcessIdentityError):
            identity_from_process(FakeProcess(name="", created_at=1000.0))

    def test_accepts_same_process_identity(self):
        self.assertIsInstance(verify_process_identity(FakeProcess(), self.identity), FakeProcess)

    def test_rejects_reused_pid_with_different_name(self):
        with self.assertRaises(ProcessIdentityError):
            verify_process_identity(FakeProcess(name="other.exe"), self.identity)

    def test_rejects_reused_pid_with_same_name_but_new_creation_time(self):
        with self.assertRaises(ProcessIdentityError):
            verify_process_identity(FakeProcess(created_at=2000.0), self.identity)

    def test_protects_current_and_critical_processes(self):
        self.assertTrue(is_protected_identity(self.identity, 123, self.BLOCKED))
        critical = identity_from_process(
            FakeProcess(pid=456, name="C:\\Windows\\LSASS.EXE")
        )
        self.assertTrue(is_protected_identity(critical, 999, self.BLOCKED))
        self.assertFalse(is_protected_identity(self.identity, 999, self.BLOCKED))

    def test_get_verified_process_reopens_and_checks_identity(self):
        calls = []

        def factory(pid):
            calls.append(pid)
            return FakeProcess(pid=pid)

        process = get_verified_process(factory, self.identity, 999, self.BLOCKED)
        self.assertEqual(calls, [123])
        self.assertIsInstance(process, FakeProcess)

    def test_factory_failure_fails_closed(self):
        def factory(_pid):
            raise OSError("gone")

        with self.assertRaises(ProcessIdentityError):
            get_verified_process(factory, self.identity, 999, self.BLOCKED)

    def test_termination_revalidates_before_action(self):
        process = FakeProcess()
        result = terminate_process_safely(
            lambda _pid: process, self.identity, 999, self.BLOCKED, timeout=3
        )
        self.assertIs(result, process)
        self.assertTrue(process.terminated)
        self.assertEqual(process.wait_timeout, 3)

    def test_reused_pid_is_never_terminated(self):
        replacement = FakeProcess(name="different.exe", created_at=2000.0)
        with self.assertRaises(ProcessIdentityError):
            terminate_process_safely(
                lambda _pid: replacement, self.identity, 999, self.BLOCKED
            )
        self.assertFalse(replacement.terminated)

    def test_critical_process_is_never_opened_or_terminated(self):
        critical = identity_from_process(FakeProcess(pid=456, name="lsass.exe"))
        called = []
        with self.assertRaises(ProcessIdentityError):
            terminate_process_safely(
                lambda pid: called.append(pid), critical, 999, self.BLOCKED
            )
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
