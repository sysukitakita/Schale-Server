import gzip
import importlib.util
import json
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


ROOT = Path(__file__).resolve().parents[1]
CRYPTO_PATH = ROOT / "ba_server" / "crypto.py"


def load_crypto_module():
    spec = importlib.util.spec_from_file_location("schale_crypto_test", CRYPTO_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def xor_bytes(data: bytes, key: bytes) -> bytes:
    return bytes(value ^ key[index % len(key)] for index, value in enumerate(data))


class HandshakeRsaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=4096,
        )
        cls.public_key = cls.private_key.public_key()
        cls.crypto = load_crypto_module()

    def _packet(self, padding_scheme) -> tuple[bytes, dict]:
        expected = {
            "ClientGeneratedKey": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            "ClientGeneratedIV": "BBBBBBBBBBBBBBBBBBBBBB==",
        }
        plaintext = json.dumps(expected, separators=(",", ":")).encode("utf-8")
        ciphertext = self.public_key.encrypt(plaintext, padding_scheme)
        compressed = gzip.compress(ciphertext)
        xor_key = b"\x12\x34\x56\x78"
        payload = xor_bytes(b"\x00\x00\x00\x00" + compressed, xor_key)
        return b"\x00" * 10 + payload, expected

    def _parse_with_key(self, packet: bytes, private_key):
        previous = self.crypto.PRIVATE_KEY
        self.crypto.PRIVATE_KEY = private_key
        try:
            return self.crypto.parse_handshake_packet(packet)
        finally:
            self.crypto.PRIVATE_KEY = previous

    def test_parses_4096_bit_oaep_sha1_handshake(self):
        packet, expected = self._packet(
            padding.OAEP(
                mgf=padding.MGF1(hashes.SHA1()),
                algorithm=hashes.SHA1(),
                label=None,
            )
        )
        self.assertEqual(
            self._parse_with_key(packet, self.private_key),
            expected,
        )

    def test_parses_4096_bit_oaep_sha256_handshake(self):
        packet, expected = self._packet(
            padding.OAEP(
                mgf=padding.MGF1(hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            )
        )
        self.assertEqual(
            self._parse_with_key(packet, self.private_key),
            expected,
        )

    def test_rejects_ciphertext_length_for_wrong_key_size(self):
        packet, _ = self._packet(
            padding.OAEP(
                mgf=padding.MGF1(hashes.SHA1()),
                algorithm=hashes.SHA1(),
                label=None,
            )
        )
        wrong_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        self.assertIsNone(self._parse_with_key(packet, wrong_key))


if __name__ == "__main__":
    unittest.main()
