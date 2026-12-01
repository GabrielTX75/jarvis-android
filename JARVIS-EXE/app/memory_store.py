"""Explicit, local-only memory for JARVIS EXE.

Memory is encrypted at rest with Windows DPAPI for the current Windows user.
Legacy plaintext JSON is migrated on first read. No plaintext fallback is used.
"""
import ctypes
import errno
import json
import os
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


_FILE_HEADER = b"JARVIS-MEMORY-DPAPI-V1\n"
_BACKUP_HEADER = b"JARVIS-MEMORY-BACKUP-DPAPI-V1\n"
_ORIGINAL_HEADER = b"JARVIS-MEMORY-ORIGINAL-DPAPI-V1\n"
_BACKUP_MAX_BYTES = 1_000_000
_CREDENTIAL_PATTERN = re.compile(
    r"\b(api[_ -]?key|senha|password|token|secret|chave privada|private key)\b",
    re.IGNORECASE,
)
_UI_FORBIDDEN = 0x1
_LOCK_TIMEOUT_SECONDS = 30.0
_LOCK_POLL_SECONDS = 0.05
_PATH_LOCKS = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _thread_lock_for(path):
    """Share a re-entrant thread lock across instances using the same file."""
    key = os.path.normcase(str(Path(path).resolve()))
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock


@contextmanager
def _interprocess_lock(path):
    """Serialize access across processes with a persistent sidecar lock file."""
    lock_path = path.with_name(path.name + ".lock")
    stream = None
    backend = None
    locked = False
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        stream = lock_path.open("a+b")
        if os.name == "nt":
            import msvcrt
            backend = "windows"
            # msvcrt locks a byte range starting at the current file position.
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
        else:
            try:
                import fcntl
            except ImportError as exc:
                raise MemoryStorageError(
                    "Este sistema não oferece bloqueio de arquivo compatível."
                ) from exc
            backend = "posix"

        deadline = time.monotonic() + _LOCK_TIMEOUT_SECONDS
        while True:
            try:
                if backend == "windows":
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(
                        stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB
                    )
                locked = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise MemoryStorageError(
                        "A memória está ocupada por outra instância. Tente novamente."
                    ) from exc
                time.sleep(_LOCK_POLL_SECONDS)

        yield
    except MemoryStorageError:
        raise
    except OSError as exc:
        raise MemoryStorageError(
            "Não foi possível coordenar o acesso à memória local."
        ) from exc
    finally:
        if stream is not None:
            if locked:
                try:
                    if backend == "windows":
                        import msvcrt
                        stream.seek(0)
                        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    elif backend == "posix":
                        import fcntl
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                except OSError:
                    # Closing the handle also releases the OS lock.
                    pass
            stream.close()


class MemoryStorageError(RuntimeError):
    """Raised when encrypted local memory cannot be read or written safely."""


def _dpapi_transform(data, decrypt=False):
    """Protect/unprotect bytes using DPAPI, scoped to the current Windows user."""
    if os.name != "nt":
        raise MemoryStorageError(
            "A memória protegida exige o Windows. Nenhum dado foi salvo em texto puro."
        )

    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    output = DATA_BLOB()
    local_free = None
    description = wintypes.LPWSTR()
    try:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        source_buffer = ctypes.create_string_buffer(data, len(data))
        source = DATA_BLOB(
            len(data), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_byte))
        )
        local_free = kernel32.LocalFree
        local_free.argtypes = [ctypes.c_void_p]
        local_free.restype = ctypes.c_void_p

        if decrypt:
            transform = crypt32.CryptUnprotectData
            transform.argtypes = [
                ctypes.POINTER(DATA_BLOB),
                ctypes.POINTER(wintypes.LPWSTR),
                ctypes.POINTER(DATA_BLOB),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(DATA_BLOB),
            ]
            transform.restype = wintypes.BOOL
            succeeded = transform(
                ctypes.byref(source),
                ctypes.byref(description),
                None,
                None,
                None,
                _UI_FORBIDDEN,
                ctypes.byref(output),
            )
        else:
            transform = crypt32.CryptProtectData
            transform.argtypes = [
                ctypes.POINTER(DATA_BLOB),
                wintypes.LPCWSTR,
                ctypes.POINTER(DATA_BLOB),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(DATA_BLOB),
            ]
            transform.restype = wintypes.BOOL
            succeeded = transform(
                ctypes.byref(source),
                "JARVIS local memory",
                None,
                None,
                None,
                _UI_FORBIDDEN,
                ctypes.byref(output),
            )

        if not succeeded:
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(output.pbData, output.cbData)
    except Exception as exc:
        if isinstance(exc, MemoryStorageError):
            raise
        action = "descriptografar" if decrypt else "proteger"
        raise MemoryStorageError(
            f"O Windows não conseguiu {action} a memória local. O arquivo original foi preservado."
        ) from exc
    finally:
        # DPAPI allocates its output and optional description with LocalAlloc.
        if local_free is not None:
            try:
                if output.pbData:
                    local_free(ctypes.cast(output.pbData, ctypes.c_void_p))
            except Exception:
                pass
            try:
                if description:
                    local_free(ctypes.cast(description, ctypes.c_void_p))
            except Exception:
                pass


class LocalMemory:
    def __init__(self, path, max_items=100, max_chars=500,
                 protector=None, unprotector=None):
        self.path = Path(path)
        self.max_items = max_items
        self.max_chars = max_chars
        # Instances in this process share a lock; a sidecar OS lock coordinates processes.
        self._lock = _thread_lock_for(self.path)
        self._protector = protector or (lambda value: _dpapi_transform(value, decrypt=False))
        self._unprotector = unprotector or (lambda value: _dpapi_transform(value, decrypt=True))

    @contextmanager
    def _guarded(self):
        with self._lock:
            with _interprocess_lock(self.path):
                yield

    def _load(self):
        if not self.path.exists():
            return []
        try:
            raw = self.path.read_bytes()
        except OSError as exc:
            raise MemoryStorageError("Não foi possível ler o arquivo de memória local.") from exc

        if raw.startswith(_FILE_HEADER):
            try:
                payload = self._unprotector(raw[len(_FILE_HEADER):])
                data = json.loads(payload.decode("utf-8"))
            except Exception as exc:
                raise MemoryStorageError(
                    "A memória criptografada não pôde ser aberta. O arquivo foi preservado; "
                    "verifique se você está na mesma conta do Windows."
                ) from exc
        else:
            # One-time migration from the previous plaintext JSON format.
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise MemoryStorageError(
                    "O arquivo antigo de memória está inválido. Ele foi preservado sem alterações."
                ) from exc
            if not isinstance(data, list) or any(not isinstance(item, str) for item in data):
                raise MemoryStorageError(
                    "O formato antigo de memória é inválido. O arquivo foi preservado."
                )
            self._save(data[-self.max_items:])

        if not isinstance(data, list) or any(not isinstance(item, str) for item in data):
            raise MemoryStorageError(
                "O conteúdo da memória local é inválido. O arquivo foi preservado."
            )
        return data[-self.max_items:]

    def list(self):
        with self._guarded():
            return self._load()

    def remember(self, fact):
        with self._guarded():
            value = " ".join(str(fact).split()).strip()
            if not value:
                raise ValueError("Informe algo para lembrar.")
            if len(value) > self.max_chars:
                raise ValueError(f"A memória aceita até {self.max_chars} caracteres por item.")
            if _CREDENTIAL_PATTERN.search(value):
                raise ValueError("Não salve senhas, tokens ou chaves de API na memória do JARVIS.")
            items = self._load()
            if value.casefold() not in {item.casefold() for item in items}:
                items.append(value)
            self._save(items[-self.max_items:])
            return value

    def forget(self, index=None):
        with self._guarded():
            items = self._load()
            if index is None:
                self._save([])
                return len(items)
            if index < 1 or index > len(items):
                raise IndexError("Número de memória inválido.")
            removed = items.pop(index - 1)
            self._save(items)
            return removed

    def _save(self, items):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
        try:
            encrypted = _FILE_HEADER + self._protector(payload)
        except Exception as exc:
            if isinstance(exc, MemoryStorageError):
                raise
            raise MemoryStorageError(
                "Não foi possível criptografar a memória. Nenhum dado foi salvo em texto puro."
            ) from exc

        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            with temp.open("wb") as stream:
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
        except OSError as exc:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise MemoryStorageError("Não foi possível salvar a memória criptografada.") from exc


    def _validate_backup_items(self, items):
        if not isinstance(items, list) or len(items) > self.max_items:
            raise MemoryStorageError("O backup contém uma quantidade inválida de fatos.")
        for item in items:
            if not isinstance(item, str) or not item.strip() or len(item) > self.max_chars:
                raise MemoryStorageError("O backup contém um fato inválido ou acima do limite permitido.")
            if _CREDENTIAL_PATTERN.search(item):
                raise MemoryStorageError("O backup contém conteúdo semelhante a uma credencial; ele não foi restaurado.")

    def _backup_bytes(self, items):
        self._validate_backup_items(items)
        envelope = {
            "format": "jarvis-memory-backup",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "items": items,
        }
        payload = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        try:
            protected = self._protector(payload)
        except Exception as exc:
            raise MemoryStorageError(
                "Não foi possível criptografar o backup. Nenhum dado foi exportado em texto puro."
            ) from exc
        if not isinstance(protected, (bytes, bytearray)):
            raise MemoryStorageError("O mecanismo de proteção retornou um formato inválido.")
        result = _BACKUP_HEADER + bytes(protected)
        if len(result) > _BACKUP_MAX_BYTES:
            raise MemoryStorageError("O backup excede o tamanho máximo permitido.")
        return result

    def _write_backup_file(self, destination, content, overwrite=False):
        temporary = None
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists() and destination.is_dir():
                raise MemoryStorageError("O destino escolhido é uma pasta, não um arquivo.")
            if destination.exists() and not overwrite:
                raise MemoryStorageError(
                    "Já existe um arquivo nesse destino. Escolha outro nome ou confirme a substituição."
                )
            descriptor, temporary_name = tempfile.mkstemp(
                prefix="." + destination.name + ".",
                suffix=".tmp",
                dir=str(destination.parent),
            )
            temporary = Path(temporary_name)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if overwrite:
                os.replace(temporary, destination)
            elif os.name == "nt":
                # Windows rename fails if the destination appeared after the pre-check.
                os.rename(temporary, destination)
            else:
                # A hard link publishes the completed file without replacing an existing one.
                os.link(temporary, destination)
                temporary.unlink()
        except MemoryStorageError:
            raise
        except FileExistsError as exc:
            raise MemoryStorageError(
                "Já existe um arquivo nesse destino. Nenhum backup foi substituído."
            ) from exc
        except OSError as exc:
            raise MemoryStorageError("Não foi possível gravar o backup criptografado.") from exc
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def _is_internal_memory_path(self, candidate):
        try:
            candidate_key = os.path.normcase(str(Path(candidate).expanduser().resolve()))
            protected = (
                self.path,
                self.path.with_name(self.path.name + ".lock"),
                self.path.with_suffix(self.path.suffix + ".tmp"),
            )
            return any(
                candidate_key == os.path.normcase(str(path.resolve()))
                for path in protected
            )
        except (OSError, RuntimeError) as exc:
            raise MemoryStorageError("O caminho escolhido é inválido.") from exc

    def create_backup(self, destination, overwrite=False):
        """Create a DPAPI-encrypted backup for this Windows user."""
        destination = Path(destination).expanduser()
        with self._guarded():
            if self._is_internal_memory_path(destination):
                raise MemoryStorageError(
                    "O backup não pode substituir o arquivo de memória, a trava ou o arquivo temporário do JARVIS."
                )
            items = self._load()
            backup = self._backup_bytes(items)
            self._write_backup_file(destination, backup, overwrite=overwrite)
            return destination

    def _read_backup_items(self, source):
        source = Path(source).expanduser()
        try:
            if self._is_internal_memory_path(source):
                raise MemoryStorageError("Arquivos internos da memória não são backups restauráveis.")
            if not source.is_file() or source.stat().st_size > _BACKUP_MAX_BYTES:
                raise MemoryStorageError("O arquivo selecionado não é um backup válido.")
            raw = source.read_bytes()
        except MemoryStorageError:
            raise
        except OSError as exc:
            raise MemoryStorageError("Não foi possível ler o arquivo de backup.") from exc

        if len(raw) > _BACKUP_MAX_BYTES or not raw.startswith(_BACKUP_HEADER):
            raise MemoryStorageError("O arquivo selecionado não é um backup JARVIS reconhecido.")
        try:
            payload = self._unprotector(raw[len(_BACKUP_HEADER):])
            envelope = json.loads(payload.decode("utf-8"))
        except Exception as exc:
            raise MemoryStorageError(
                "O backup está corrompido ou foi criado por outra conta do Windows. "
                "Nenhuma memória foi alterada."
            ) from exc

        if not isinstance(envelope, dict) or set(envelope) != {
            "format", "version", "created_at", "items"
        }:
            raise MemoryStorageError("A estrutura do backup é inválida. Nenhuma memória foi alterada.")
        if envelope.get("format") != "jarvis-memory-backup" or type(envelope.get("version")) is not int or envelope["version"] != 1:
            raise MemoryStorageError("A versão do backup não é compatível com este JARVIS.")
        created_at = envelope.get("created_at")
        try:
            timestamp = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                raise ValueError("timestamp sem fuso")
        except (AttributeError, TypeError, ValueError) as exc:
            raise MemoryStorageError("A data do backup é inválida.") from exc
        items = envelope.get("items")
        self._validate_backup_items(items)
        return items

    def _next_rollback_backup_path(self):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        base = self.path.with_name(self.path.name + ".pre-restore-" + stamp + ".jmbak")
        candidate = base
        suffix = 1
        while candidate.exists():
            candidate = base.with_name(base.name + f"-{suffix}")
            suffix += 1
        return candidate

    def _preserve_original_file_bytes(self):
        try:
            raw = self.path.read_bytes()
        except OSError as exc:
            raise MemoryStorageError("Não foi possível preservar o arquivo de memória atual.") from exc
        if len(raw) > _BACKUP_MAX_BYTES:
            raise MemoryStorageError("O arquivo atual excede o limite de preservação segura.")
        try:
            protected = self._protector(raw)
        except Exception as exc:
            raise MemoryStorageError(
                "Não foi possível proteger o arquivo atual antes da restauração. "
                "A memória existente foi preservada."
            ) from exc
        if not isinstance(protected, (bytes, bytearray)):
            raise MemoryStorageError("O mecanismo de proteção retornou um formato inválido.")
        return _ORIGINAL_HEADER + bytes(protected)

    def _next_original_preservation_path(self):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        base = self.path.with_name(
            self.path.name + ".pre-restore-original-" + stamp + ".jmor"
        )
        candidate = base
        suffix = 1
        while candidate.exists():
            candidate = base.with_name(base.name + f"-{suffix}")
            suffix += 1
        return candidate

    def restore_backup(self, source):
        """Restore a backup while preserving the previous readable or unreadable file."""
        with self._guarded():
            items = self._read_backup_items(source)
            rollback = None
            if self.path.exists():
                try:
                    current_items = self._load()
                except MemoryStorageError:
                    rollback = self._next_original_preservation_path()
                    preserved = self._preserve_original_file_bytes()
                    self._write_backup_file(rollback, preserved, overwrite=False)
                else:
                    try:
                        rollback_bytes = self._backup_bytes(current_items)
                    except MemoryStorageError:
                        # Preserve legacy/corrupt content without exporting its facts.
                        rollback = self._next_original_preservation_path()
                        preserved = self._preserve_original_file_bytes()
                        self._write_backup_file(rollback, preserved, overwrite=False)
                    else:
                        rollback = self._next_rollback_backup_path()
                        self._write_backup_file(rollback, rollback_bytes, overwrite=False)
            try:
                self._save(items)
            except Exception as exc:
                if rollback is not None:
                    raise MemoryStorageError(
                        "A restauração não foi concluída. O arquivo atual foi preservado; "
                        f"a cópia protegida do estado anterior está em: {rollback}"
                    ) from exc
                raise
            return rollback

    def prompt_context(self, limit=20):
        items = self.list()[-limit:]
        if not items:
            return ""
        return "FATOS SALVOS LOCALMENTE A PEDIDO DO USUÁRIO (podem estar desatualizados):\n" + "\n".join(f"- {item}" for item in items)
