import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from ba_utils import patcher


class RsaPatcherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key_dir = tempfile.TemporaryDirectory()
        cls.private_path = Path(cls.key_dir.name) / "private.pem"
        cls.public_path = Path(cls.key_dir.name) / "public.pem"
        patcher.generate_key_pair(cls.private_path, cls.public_path)
        cls.public_pem = patcher.load_public_pem(cls.public_path)
        cls.target_chunks = patcher.split_public_key(cls.public_pem)

    @classmethod
    def tearDownClass(cls):
        cls.key_dir.cleanup()

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.metadata_path = self.root / "global-metadata.dat"
        self.data = bytearray(b"A" * 10000)
        self.offsets = (512, 3000, 6400)
        for offset, chunk in zip(self.offsets, patcher.OFFICIAL_CHUNKS):
            self.data[offset : offset + len(chunk)] = chunk
        self.original = bytes(self.data)
        self.metadata_path.write_bytes(self.original)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_patch_and_restore_round_trip(self):
        result = patcher.patch_metadata(self.metadata_path, self.public_pem)

        self.assertEqual(result.action, "patched")
        self.assertEqual(result.offsets, self.offsets)
        self.assertTrue(result.state_path.is_file())
        self.assertTrue(result.backup_path.is_file())
        self.assertEqual(result.backup_path.read_bytes(), self.original)

        patched = self.metadata_path.read_bytes()
        for offset, chunk in zip(self.offsets, self.target_chunks):
            self.assertEqual(patched[offset : offset + len(chunk)], chunk)

        inspection = patcher.inspect_metadata(self.metadata_path, self.public_pem)
        self.assertEqual(inspection["status"], "patched")

        restored = patcher.restore_metadata(self.metadata_path)
        self.assertTrue(restored.state_removed)
        self.assertTrue(restored.backup_removed)
        self.assertEqual(self.metadata_path.read_bytes(), self.original)
        self.assertFalse(result.state_path.exists())
        self.assertFalse(result.backup_path.exists())

    def test_second_patch_is_idempotent(self):
        first = patcher.patch_metadata(self.metadata_path, self.public_pem)
        patched_bytes = self.metadata_path.read_bytes()

        second = patcher.patch_metadata(self.metadata_path, self.public_pem)

        self.assertEqual(second.action, "already_patched")
        self.assertEqual(self.metadata_path.read_bytes(), patched_bytes)
        self.assertEqual(first.offsets, second.offsets)

    def test_ambiguous_chunk_aborts_without_writes(self):
        data = bytearray(self.original)
        data[9000 : 9000 + len(patcher.OFFICIAL_CHUNKS[0])] = (
            patcher.OFFICIAL_CHUNKS[0]
        )
        self.metadata_path.write_bytes(data)

        with self.assertRaises(patcher.PatchError):
            patcher.patch_metadata(self.metadata_path, self.public_pem)

        self.assertEqual(self.metadata_path.read_bytes(), bytes(data))
        self.assertFalse(Path(f"{self.metadata_path}{patcher.STATE_SUFFIX}").exists())
        self.assertFalse(Path(f"{self.metadata_path}{patcher.BACKUP_SUFFIX}").exists())

    def test_missing_chunk_aborts_without_writes(self):
        data = bytearray(self.original)
        data[self.offsets[0]] ^= 0xFF
        self.metadata_path.write_bytes(data)

        with self.assertRaises(patcher.PatchError):
            patcher.patch_metadata(self.metadata_path, self.public_pem)

        self.assertEqual(self.metadata_path.read_bytes(), bytes(data))

    def test_dry_run_does_not_modify_any_file(self):
        result = patcher.patch_metadata(
            self.metadata_path,
            self.public_pem,
            dry_run=True,
        )

        self.assertEqual(result.action, "dry_run")
        self.assertEqual(self.metadata_path.read_bytes(), self.original)
        self.assertFalse(result.state_path.exists())
        self.assertFalse(result.backup_path.exists())

    def test_restore_refuses_after_client_changes(self):
        result = patcher.patch_metadata(self.metadata_path, self.public_pem)
        changed = bytearray(self.metadata_path.read_bytes())
        changed[100] ^= 0x01
        self.metadata_path.write_bytes(changed)

        with self.assertRaises(patcher.PatchError):
            patcher.restore_metadata(self.metadata_path)

        self.assertEqual(self.metadata_path.read_bytes(), bytes(changed))
        self.assertTrue(result.state_path.is_file())

    def test_restore_from_backup_handles_missing_state(self):
        result = patcher.patch_metadata(self.metadata_path, self.public_pem)
        result.state_path.unlink()

        with self.assertRaises(patcher.PatchError):
            patcher.restore_metadata(self.metadata_path)

        restored = patcher.restore_metadata(
            self.metadata_path,
            from_backup=True,
        )
        self.assertTrue(restored.state_removed)
        self.assertEqual(self.metadata_path.read_bytes(), self.original)
        self.assertTrue(result.backup_path.is_file())

    def test_restore_cleans_sidecars_after_interrupted_cleanup(self):
        result = patcher.patch_metadata(self.metadata_path, self.public_pem)
        self.metadata_path.write_bytes(self.original)

        restored = patcher.restore_metadata(self.metadata_path)

        self.assertTrue(restored.state_removed)
        self.assertTrue(restored.backup_removed)
        self.assertEqual(self.metadata_path.read_bytes(), self.original)
        self.assertFalse(result.state_path.exists())
        self.assertFalse(result.backup_path.exists())

    def test_rejects_non_4096_bit_key(self):
        small_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = small_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        with self.assertRaises(patcher.PatchError):
            patcher.public_pem_from_key(
                serialization.load_pem_public_key(pem)
            )


if __name__ == "__main__":
    unittest.main()
