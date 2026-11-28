"""Fail-closed identity checks for user-requested process termination."""
from dataclasses import dataclass
import math


class ProcessIdentityError(RuntimeError):
    """Raised when a listed process can no longer be identified safely."""


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    name: str
    created_at: float


def _make_identity(pid, name, created_at):
    try:
        pid = int(pid)
        created_at = float(created_at)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ProcessIdentityError("Identidade de processo inválida.") from exc
    name = str(name or "").strip()
    if pid <= 0 or not name or not math.isfinite(created_at) or created_at <= 0:
        raise ProcessIdentityError("Identidade de processo incompleta.")
    return ProcessIdentity(pid=pid, name=name, created_at=created_at)


def identity_from_process(process):
    """Capture PID, executable name and creation time from psutil-like objects."""
    info = getattr(process, "info", None) or {}
    pid = info.get("pid", getattr(process, "pid", None))
    name = info.get("name") or process.name()
    created_at = info.get("create_time")
    if created_at is None:
        created_at = process.create_time()
    return _make_identity(pid, name, created_at)


def _normalized_name(value):
    return str(value or "").replace("\\", "/").rsplit("/", 1)[-1].strip().casefold()


def is_protected_identity(identity, current_pid, blocked_names):
    blocked = {_normalized_name(name) for name in blocked_names}
    return (
        identity.pid == int(current_pid)
        or _normalized_name(identity.name) in blocked
    )


def verify_process_identity(process, expected):
    """Reject a PID whose executable or creation timestamp changed."""
    actual = identity_from_process(process)
    if (
        actual.pid != expected.pid
        or actual.name.casefold() != expected.name.casefold()
        or actual.created_at != expected.created_at
    ):
        raise ProcessIdentityError(
            "O processo mudou desde a atualização da lista. Nenhuma ação foi executada."
        )
    return process


def get_verified_process(process_factory, expected, current_pid, blocked_names):
    """Re-open and verify a process immediately before showing/performing an action."""
    if is_protected_identity(expected, current_pid, blocked_names):
        raise ProcessIdentityError("O JARVIS não encerra esse processo protegido.")
    try:
        process = process_factory(expected.pid)
        return verify_process_identity(process, expected)
    except ProcessIdentityError:
        raise
    except Exception as exc:
        raise ProcessIdentityError(
            "O processo não está mais disponível ou não pode ser identificado."
        ) from exc


def terminate_process_safely(
    process_factory, expected, current_pid, blocked_names, timeout=5
):
    """Revalidate the selected process immediately before graceful termination."""
    process = get_verified_process(
        process_factory, expected, current_pid, blocked_names
    )
    process.terminate()
    process.wait(timeout=timeout)
    return process
