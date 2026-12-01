import base64
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from memory_store import LocalMemory, MemoryStorageError, _BACKUP_HEADER, _FILE_HEADER, _ORIGINAL_HEADER


def test_protect(value):
    return b"TEST-ENCRYPTED:" + base64.b64encode(value)


def test_unprotect(value):
    prefix = b"TEST-ENCRYPTED:"
    if not value.startswith(prefix):
        raise ValueError("invalid test ciphertext")
    return base64.b64decode(value[len(prefix):], validate=True)


def make_store(path, **kwargs):
    return LocalMemory(path, protector=test_protect, unprotector=test_unprotect, **kwargs)


def make_envelope(items):
    return {
        "format": "jarvis-memory-backup",
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "items": items,
    }


class LocalMemoryBackupTests(unittest.TestCase):
    def test_backup_is_encrypted_and_restore_creates_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            memory_path = root / "memory.json"
            backup_path = root / "memoria.jmbak"
            store = make_store(memory_path)
            store.remember("fato original")

            self.assertEqual(store.create_backup(backup_path), backup_path)
            raw_backup = backup_path.read_bytes()
            self.assertTrue(raw_backup.startswith(_BACKUP_HEADER))
            self.assertNotIn(b"fato original", raw_backup)

            store.remember("fato mais recente")
            rollback = store.restore_backup(backup_path)

            self.assertEqual(store.list(), ["fato original"])
            self.assertIsNotNone(rollback)
            self.assertTrue(rollback.is_file())
            self.assertTrue(rollback.read_bytes().startswith(_BACKUP_HEADER))
            rollback_payload = test_unprotect(rollback.read_bytes()[len(_BACKUP_HEADER):])
            rollback_envelope = json.loads(rollback_payload.decode("utf-8"))
            self.assertEqual(
                rollback_envelope["items"],
                ["fato original", "fato mais recente"],
            )

    def test_backup_refuses_overwrite_without_explicit_permission(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = make_store(root / "memory.json")
            backup = root / "memoria.jmbak"
            store.remember("primeiro estado")
            store.create_backup(backup)
            original_backup = backup.read_bytes()

            store.remember("segundo estado")
            with self.assertRaises(MemoryStorageError):
                store.create_backup(backup)
            self.assertEqual(backup.read_bytes(), original_backup)

            store.create_backup(backup, overwrite=True)
            payload = test_unprotect(backup.read_bytes()[len(_BACKUP_HEADER):])
            envelope = json.loads(payload.decode("utf-8"))
            self.assertEqual(envelope["items"], ["primeiro estado", "segundo estado"])

    def test_backup_and_restore_reject_the_active_memory_file(self):
        with tempfile.TemporaryDirectory() as folder:
            memory_path = Path(folder) / "memory.json"
            store = make_store(memory_path)
            store.remember("não substituir")
            original = memory_path.read_bytes()

            with self.assertRaises(MemoryStorageError):
                store.create_backup(memory_path, overwrite=True)
            with self.assertRaises(MemoryStorageError):
                store.create_backup(memory_path.with_name(memory_path.name + ".lock"), overwrite=True)
            with self.assertRaises(MemoryStorageError):
                store.create_backup(memory_path.with_suffix(memory_path.suffix + ".tmp"), overwrite=True)
            with self.assertRaises(MemoryStorageError):
                store.restore_backup(memory_path)
            self.assertEqual(memory_path.read_bytes(), original)

    def test_invalid_or_tampered_backup_does_not_change_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            memory_path = root / "memory.json"
            store = make_store(memory_path)
            store.remember("preservar estado")
            original = memory_path.read_bytes()
            bad_backup = root / "corrompido.jmbak"
            bad_backup.write_bytes(_BACKUP_HEADER + b"conteudo adulterado")

            with self.assertRaises(MemoryStorageError):
                store.restore_backup(bad_backup)

            self.assertEqual(memory_path.read_bytes(), original)
            self.assertEqual(list(root.glob("memory.json.pre-restore-*.jmbak")), [])

    def test_restore_recovers_when_active_memory_is_corrupt_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = make_store(root / "source.json")
            source.remember("fato recuperado")
            backup_path = root / "source.jmbak"
            source.create_backup(backup_path)

            memory_path = root / "memory.json"
            original = b"{broken legacy memory"
            memory_path.write_bytes(original)
            target = make_store(memory_path)

            preserved = target.restore_backup(backup_path)

            self.assertEqual(target.list(), ["fato recuperado"])
            self.assertIsNotNone(preserved)
            self.assertTrue(str(preserved).endswith(".jmor"))
            raw_preserved = preserved.read_bytes()
            self.assertTrue(raw_preserved.startswith(_ORIGINAL_HEADER))
            self.assertNotIn(original, raw_preserved)
            self.assertEqual(
                test_unprotect(raw_preserved[len(_ORIGINAL_HEADER):]),
                original,
            )

    def test_restore_preserves_legacy_sensitive_content_without_plaintext_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = make_store(root / "source.json")
            source.remember("fato recuperado")
            backup_path = root / "source.jmbak"
            source.create_backup(backup_path)

            memory_path = root / "memory.json"
            legacy_payload = json.dumps(["token legado"]).encode("utf-8")
            original = _FILE_HEADER + test_protect(legacy_payload)
            memory_path.write_bytes(original)
            target = make_store(memory_path)

            preserved = target.restore_backup(backup_path)

            self.assertEqual(target.list(), ["fato recuperado"])
            self.assertTrue(str(preserved).endswith(".jmor"))
            raw_preserved = preserved.read_bytes()
            self.assertTrue(raw_preserved.startswith(_ORIGINAL_HEADER))
            self.assertNotIn(b"token legado", raw_preserved)
            self.assertEqual(
                test_unprotect(raw_preserved[len(_ORIGINAL_HEADER):]),
                original,
            )

    def test_restore_aborts_if_unreadable_memory_cannot_be_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = make_store(root / "source.json")
            source.remember("fato recuperado")
            backup_path = root / "source.jmbak"
            source.create_backup(backup_path)

            memory_path = root / "memory.json"
            original = b"{broken legacy memory"
            memory_path.write_bytes(original)

            def fail_protection(_value):
                raise RuntimeError("protection unavailable")

            target = LocalMemory(
                memory_path,
                protector=fail_protection,
                unprotector=test_unprotect,
            )
            with self.assertRaises(MemoryStorageError):
                target.restore_backup(backup_path)

            self.assertEqual(memory_path.read_bytes(), original)
            self.assertEqual(list(root.glob("memory.json.pre-restore-original-*.jmor")), [])

    def test_backup_created_by_another_protection_context_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            memory_path = root / "memory.json"
            backup_path = root / "memoria.jmbak"
            creator = make_store(memory_path)
            creator.remember("estado atual")
            creator.create_backup(backup_path)
            original = memory_path.read_bytes()

            def cannot_decrypt(_value):
                raise ValueError("different protection context")

            other_context = LocalMemory(
                memory_path,
                protector=test_protect,
                unprotector=cannot_decrypt,
            )
            with self.assertRaises(MemoryStorageError):
                other_context.restore_backup(backup_path)

            self.assertEqual(memory_path.read_bytes(), original)

    def test_restore_rejects_credential_like_content(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            memory_path = root / "memory.json"
            backup_path = root / "com-credencial.jmbak"
            store = make_store(memory_path)
            store.remember("fato seguro")
            original = memory_path.read_bytes()
            payload = json.dumps(
                make_envelope(["token secreto"]),
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            backup_path.write_bytes(_BACKUP_HEADER + test_protect(payload))

            with self.assertRaises(MemoryStorageError):
                store.restore_backup(backup_path)

            self.assertEqual(memory_path.read_bytes(), original)

    def test_restore_enforces_item_count_and_character_limits(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            memory_path = root / "memory.json"
            store = make_store(memory_path, max_items=1, max_chars=8)
            store.remember("seguro")
            original = memory_path.read_bytes()

            for index, items in enumerate((["um", "dois"], ["nove chars"])):
                backup_path = root / f"limite-{index}.jmbak"
                payload = json.dumps(
                    make_envelope(items),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
                backup_path.write_bytes(_BACKUP_HEADER + test_protect(payload))
                with self.assertRaises(MemoryStorageError):
                    store.restore_backup(backup_path)
                self.assertEqual(memory_path.read_bytes(), original)

    def test_backup_protection_failure_creates_no_partial_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            memory_path = root / "memory.json"
            backup_path = root / "falha.jmbak"
            original_store = make_store(memory_path)
            original_store.remember("estado preservado")
            original = memory_path.read_bytes()

            def fail_protection(_value):
                raise RuntimeError("protection unavailable")

            failing_store = LocalMemory(
                memory_path,
                protector=fail_protection,
                unprotector=test_unprotect,
            )
            with self.assertRaises(MemoryStorageError):
                failing_store.create_backup(backup_path)

            self.assertFalse(backup_path.exists())
            self.assertEqual(memory_path.read_bytes(), original)

    def test_failed_restore_keeps_active_memory_and_encrypted_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = make_store(root / "source.json")
            source.remember("estado do backup")
            backup_path = root / "source.jmbak"
            source.create_backup(backup_path)

            target_path = root / "target.json"
            calls = {"count": 0}

            def fail_during_restore(value):
                calls["count"] += 1
                if calls["count"] == 3:
                    raise RuntimeError("simulated write failure")
                return test_protect(value)

            target = LocalMemory(
                target_path,
                protector=fail_during_restore,
                unprotector=test_unprotect,
            )
            target.remember("estado atual")
            original = target_path.read_bytes()

            with self.assertRaises(MemoryStorageError) as caught:
                target.restore_backup(backup_path)

            self.assertEqual(target_path.read_bytes(), original)
            rollback_files = list(root.glob("target.json.pre-restore-*.jmbak"))
            self.assertEqual(len(rollback_files), 1)
            self.assertTrue(rollback_files[0].read_bytes().startswith(_BACKUP_HEADER))
            self.assertIn(str(rollback_files[0]), str(caught.exception))

    def test_default_dpapi_backup_round_trip(self):
        if os.name != "nt":
            self.skipTest("DPAPI real test runs only on Windows")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = LocalMemory(root / "memory.json")
            backup = root / "memory.jmbak"
            store.remember("fato protegido pelo Windows")
            store.create_backup(backup)
            self.assertNotIn(b"fato protegido pelo Windows", backup.read_bytes())
            store.remember("fato posterior")
            store.restore_backup(backup)
            self.assertEqual(store.list(), ["fato protegido pelo Windows"])


if __name__ == "__main__":
    unittest.main()
