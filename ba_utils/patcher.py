"""
Blue Archive JP 4096-bit RSA metadata patcher.

The client stores its gateway 4096-bit RSA public key as three non-adjacent
segments inside global-metadata.dat. This module replaces those segments with
a locally generated key, keeps a full backup plus a small state file, and can
safely restore the original bytes later.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PRIVATE_KEY = PROJECT_ROOT / "ba_server" / "private.pem"
DEFAULT_PUBLIC_KEY = PROJECT_ROOT / "ba_server" / "public.pem"

STATE_SUFFIX = ".schale_rsa_patch.json"
BACKUP_SUFFIX = ".schale_rsa_patch.bak"
STATE_VERSION = 1

RSA_KEY_BITS = 4096
CHUNK_LENGTHS = (272, 272, 255)
RSA_PEM_LENGTH = sum(CHUNK_LENGTHS)
METADATA_MAGIC = 0xFAB11BAF

# Official 4096-bit gateway public key embedded in the JP PC client.
OFFICIAL_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MIICIjANBgkqhkiG9w0BAQEFAAOCAg8AMIICCgKCAgEAz1oODtVINPQsTIbFDiL2
IIj3YqDGxZ1WqJWfJrpo7ZqdnSIMXaVqVyM07Zguc9wczPrluDNowheP8NXe8uTR
prO7jpF9bOcrrit9Xyxf57NA5rIMqOj6/XgWzzptvvt3oUrOQJRTvEjusQCX79Ds
fhhbPRfdPzZUOPYa49MM385Z05ndNiTB9/yhxP5+5zm7TS3f6/o1Ntw9yXoRYmgR
8+JYGL6TpqtZHkqPTp6kIJrnsLyT1wRteh3oQKJaze0CM0DUUzFiqieRE8c8JAoV
jk/yRQUqVMoKbdpINYlWhF+GFE/ccSpqQymepHxfR0alspynqJwJgODCeHtwuno5
HEOwdbA8NanLVnE9qlvdeNkbODdt/XTHKOaXx+SUMHezUY0rEXp8WMim0i9IQTGa
YWeW25RjXIZswKdg0gLRJXYZXUgF3nVcqr0hi4kv1pgrFPsjI7yIThxLY0UfomkR
oe6sSBBtQUDI85s+1pZRcl8xygxOxMfFSk5RB3EntFmcf/AKaLYQbXN9RxgrvqRS
9koBBEnnrIN0zXDBioZUDOWVBeBZwAydpPGKu2mkqu3BI/Al92noEHc6fmkG5+Qm
b237xSh1DFbbQO6lxg4ABdsqgvZskYS+7BcQPjs1z2zftrnesFkqD7BhbqXUBuDY
D80B8Be5I483qSSy8DsW458CAwEAAQ==
-----END PUBLIC KEY-----"""


class PatchError(RuntimeError):
    """Raised when a safe patch or restore operation cannot proceed."""


@dataclass(frozen=True)
class PatchResult:
    action: str
    metadata_path: Path
    state_path: Path
    backup_path: Path
    offsets: tuple[int, int, int]
    key_sha256: str


@dataclass(frozen=True)
class RestoreResult:
    metadata_path: Path
    state_removed: bool
    backup_removed: bool


def normalize_public_pem(pem: str) -> bytes:
    """Normalize a PEM public key to the exact byte layout used by metadata."""
    normalized = pem.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    return normalized.encode("ascii")


def split_public_key(public_pem: str) -> tuple[bytes, bytes, bytes]:
    """Split a 4096-bit SubjectPublicKeyInfo PEM into metadata-sized chunks."""
    key_bytes = normalize_public_pem(public_pem)
    if len(key_bytes) != RSA_PEM_LENGTH:
        raise PatchError(
            f"需要 {RSA_PEM_LENGTH} 字节的 4096-bit PEM 公钥，当前为 {len(key_bytes)} 字节"
        )

    first = CHUNK_LENGTHS[0]
    second = first + CHUNK_LENGTHS[1]
    return key_bytes[:first], key_bytes[first:second], key_bytes[second:]


OFFICIAL_CHUNKS = split_public_key(OFFICIAL_PUBLIC_KEY_PEM)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    """Write a file atomically using a temporary file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    encoded = (
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    _atomic_write(path, encoded)


def public_pem_from_key(key: Any) -> str:
    """Validate a 4096-bit RSA key and return its canonical public PEM."""
    if not isinstance(key, (rsa.RSAPrivateKey, rsa.RSAPublicKey)):
        raise PatchError("密钥不是 RSA 密钥")
    if key.key_size != RSA_KEY_BITS:
        raise PatchError(
            f"需要 {RSA_KEY_BITS}-bit RSA 密钥，当前为 {key.key_size}-bit"
        )

    public_key = key.public_key() if isinstance(key, rsa.RSAPrivateKey) else key
    pem = public_key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")

    # Validate the exact metadata layout as part of key loading.
    split_public_key(pem)
    return pem


def load_public_pem(path: Path) -> str:
    """Load a public key or derive the public key from a private PEM."""
    path = Path(path).resolve()
    if not path.is_file():
        raise PatchError(f"密钥文件不存在: {path}")

    data = path.read_bytes()
    try:
        if b"PRIVATE KEY" in data:
            key = serialization.load_pem_private_key(data, password=None)
        else:
            key = serialization.load_pem_public_key(data)
    except (TypeError, ValueError) as exc:
        raise PatchError(f"无法读取 PEM 密钥: {path}: {exc}") from exc

    return public_pem_from_key(key)


def generate_key_pair(
    private_path: Path = DEFAULT_PRIVATE_KEY,
    public_path: Path = DEFAULT_PUBLIC_KEY,
    *,
    force: bool = False,
) -> tuple[Path, Path]:
    """Generate and save a matching 4096-bit RSA key pair."""
    private_path = Path(private_path).resolve()
    public_path = Path(public_path).resolve()

    existing = [path for path in (private_path, public_path) if path.exists()]
    if existing and not force:
        joined = ", ".join(str(path) for path in existing)
        raise PatchError(f"目标密钥已存在，如需覆盖请加 --force: {joined}")

    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=RSA_KEY_BITS,
    )
    public_key = private_key.public_key()

    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = public_key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    # Validate before touching either destination.
    public_pem_from_key(public_key)

    _atomic_write(private_path, private_pem)
    _atomic_write(public_path, public_pem)
    try:
        os.chmod(private_path, 0o600)
    except OSError:
        pass
    return private_path, public_path


def resolve_metadata_path(
    metadata: str | os.PathLike[str] | None = None,
    game_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """Resolve global-metadata.dat from explicit options or known JP locations."""
    relative = Path(
        "BlueArchive_Data", "il2cpp_data", "Metadata", "global-metadata.dat"
    )

    if metadata:
        path = Path(metadata).expanduser().resolve()
        if not path.is_file():
            raise PatchError(f"global-metadata.dat 不存在: {path}")
        return path

    candidates: list[Path] = []
    if game_dir:
        candidates.append(Path(game_dir).expanduser().resolve() / relative)
    if os.environ.get("SCHALE_METADATA_PATH"):
        candidates.append(Path(os.environ["SCHALE_METADATA_PATH"]).expanduser())
    if os.environ.get("SCHALE_GAME_DIR"):
        candidates.append(
            Path(os.environ["SCHALE_GAME_DIR"]).expanduser().resolve() / relative
        )

    candidates.extend(
        [
            Path(r"D:\YostarGames\BlueArchive_JP") / relative,
            Path(r"C:\YostarGames\BlueArchive_JP") / relative,
        ]
    )
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(
            Path(local_app_data) / "YostarGames" / "BlueArchive_JP" / relative
        )

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    raise PatchError(
        "未找到 global-metadata.dat，请使用 --metadata 或 --game-dir 指定路径"
    )


def _find_all(
    data: bytes, pattern: bytes, *, limit: int = 2
) -> list[int]:
    positions: list[int] = []
    start = 0
    while len(positions) < limit:
        position = data.find(pattern, start)
        if position < 0:
            break
        positions.append(position)
        start = position + 1
    return positions


def _locate_key_chunks(
    data: bytes,
    target_chunks: tuple[bytes, bytes, bytes],
) -> tuple[tuple[int, int, int], tuple[str, str, str]]:
    offsets: list[int] = []
    states: list[str] = []

    for index, (official, target) in enumerate(
        zip(OFFICIAL_CHUNKS, target_chunks), start=1
    ):
        official_matches = _find_all(data, official)
        target_matches = _find_all(data, target)

        if len(official_matches) > 1:
            raise PatchError(
                f"公钥第 {index} 段在 metadata 中匹配到多个位置，拒绝写入"
            )
        if len(target_matches) > 1:
            raise PatchError(
                f"目标公钥第 {index} 段在 metadata 中匹配到多个位置，拒绝写入"
            )
        if official_matches and target_matches:
            raise PatchError(
                f"公钥第 {index} 段同时存在官方和目标内容，文件状态异常，拒绝写入"
            )
        if official_matches:
            offsets.append(official_matches[0])
            states.append("official")
        elif target_matches:
            offsets.append(target_matches[0])
            states.append("target")
        else:
            raise PatchError(
                f"公钥第 {index} 段未在 metadata 中唯一匹配，客户端结构可能已变化"
            )

    return (offsets[0], offsets[1], offsets[2]), (
        states[0],
        states[1],
        states[2],
    )


def _default_sidecar(metadata_path: Path, suffix: str) -> Path:
    return Path(f"{metadata_path}{suffix}")


def _require_path(value: str | os.PathLike[str] | None, fallback: Path) -> Path:
    return Path(value).expanduser().resolve() if value else fallback.resolve()


def patch_metadata(
    metadata_path: Path,
    public_pem: str,
    *,
    state_path: Path | None = None,
    backup_path: Path | None = None,
    dry_run: bool = False,
) -> PatchResult:
    """Patch the client metadata and persist enough state for safe recovery."""
    metadata_path = Path(metadata_path).resolve()
    if not metadata_path.is_file():
        raise PatchError(f"global-metadata.dat 不存在: {metadata_path}")

    target_chunks = split_public_key(public_pem)
    if target_chunks == OFFICIAL_CHUNKS:
        raise PatchError("不能使用客户端内嵌的官方公钥，请生成自己的 4096-bit 密钥")

    data = metadata_path.read_bytes()
    offsets, current_states = _locate_key_chunks(data, target_chunks)
    already_patched = all(state == "target" for state in current_states)

    original_data = bytearray(data)
    patched_data = bytearray(data)
    for offset, official, target in zip(offsets, OFFICIAL_CHUNKS, target_chunks):
        original_data[offset : offset + len(official)] = official
        patched_data[offset : offset + len(target)] = target

    original_bytes = bytes(original_data)
    patched_bytes = bytes(patched_data)
    original_hash = _sha256(original_bytes)
    patched_hash = _sha256(patched_bytes)
    key_hash = hashlib.sha256(normalize_public_pem(public_pem)).hexdigest()

    state_file = _require_path(
        state_path, _default_sidecar(metadata_path, STATE_SUFFIX)
    )
    backup_file = _require_path(
        backup_path, _default_sidecar(metadata_path, BACKUP_SUFFIX)
    )

    if dry_run:
        return PatchResult(
            action="already_patched" if already_patched else "dry_run",
            metadata_path=metadata_path,
            state_path=state_file,
            backup_path=backup_file,
            offsets=offsets,
            key_sha256=key_hash,
        )

    if not backup_file.is_file() or _sha256_file(backup_file) != original_hash:
        _atomic_write(backup_file, original_bytes)

    if not already_patched:
        _atomic_write(metadata_path, patched_bytes)

    state_payload = {
        "version": STATE_VERSION,
        "metadata_path": str(metadata_path),
        "backup_path": str(backup_file),
        "rsa_key_bits": RSA_KEY_BITS,
        "chunk_lengths": list(CHUNK_LENGTHS),
        "offsets": list(offsets),
        "key_sha256": key_hash,
        "original_file_sha256": original_hash,
        "patched_file_sha256": patched_hash,
        "original_chunks": [
            base64.b64encode(chunk).decode("ascii") for chunk in OFFICIAL_CHUNKS
        ],
        "patched_chunks": [
            base64.b64encode(chunk).decode("ascii") for chunk in target_chunks
        ],
    }
    _atomic_write_json(state_file, state_payload)

    return PatchResult(
        action="already_patched" if already_patched else "patched",
        metadata_path=metadata_path,
        state_path=state_file,
        backup_path=backup_file,
        offsets=offsets,
        key_sha256=key_hash,
    )


def _load_patch_state(state_file: Path) -> dict[str, Any]:
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PatchError(f"无法读取补丁状态文件: {state_file}: {exc}") from exc

    if state.get("version") != STATE_VERSION:
        raise PatchError(f"不支持的补丁状态版本: {state.get('version')}")
    if state.get("chunk_lengths") != list(CHUNK_LENGTHS):
        raise PatchError("状态文件中的分段长度与当前补丁器不一致")
    if len(state.get("offsets", [])) != len(CHUNK_LENGTHS):
        raise PatchError("状态文件中的偏移数量无效")
    if len(state.get("original_chunks", [])) != len(CHUNK_LENGTHS):
        raise PatchError("状态文件中的原始分段数量无效")
    if len(state.get("patched_chunks", [])) != len(CHUNK_LENGTHS):
        raise PatchError("状态文件中的补丁分段数量无效")
    return state


def restore_metadata(
    metadata_path: Path,
    *,
    state_path: Path | None = None,
    backup_path: Path | None = None,
    from_backup: bool = False,
) -> RestoreResult:
    """Restore official metadata bytes without overwriting an updated client."""
    metadata_path = Path(metadata_path).resolve()
    state_file = _require_path(
        state_path, _default_sidecar(metadata_path, STATE_SUFFIX)
    )
    backup_file = _require_path(
        backup_path, _default_sidecar(metadata_path, BACKUP_SUFFIX)
    )

    if from_backup:
        if not backup_file.is_file():
            raise PatchError(f"完整备份不存在: {backup_file}")
        backup_bytes = backup_file.read_bytes()
        if not metadata_path.is_file() or metadata_path.read_bytes() != backup_bytes:
            _atomic_write(metadata_path, backup_bytes)
        state_file.unlink(missing_ok=True)
        return RestoreResult(
            metadata_path=metadata_path,
            state_removed=True,
            backup_removed=False,
        )

    if not state_file.is_file():
        if backup_file.is_file():
            raise PatchError(
                "状态文件缺失但完整备份存在；确认客户端无需保留更新时，"
                "可使用 restore --from-backup"
            )
        raise PatchError(f"补丁状态文件不存在: {state_file}")
    if not metadata_path.is_file():
        raise PatchError(f"global-metadata.dat 不存在: {metadata_path}")

    state = _load_patch_state(state_file)
    offsets = tuple(int(value) for value in state["offsets"])
    original_chunks = tuple(
        base64.b64decode(value, validate=True)
        for value in state["original_chunks"]
    )
    patched_chunks = tuple(
        base64.b64decode(value, validate=True)
        for value in state["patched_chunks"]
    )

    for index, (offset, chunk) in enumerate(
        zip(offsets, patched_chunks), start=1
    ):
        if len(chunk) != CHUNK_LENGTHS[index - 1]:
            raise PatchError(f"状态文件中的第 {index} 段长度无效")
        if offset < 0 or offset + len(chunk) > metadata_path.stat().st_size:
            raise PatchError(f"状态文件中的第 {index} 段偏移越界")

    data = metadata_path.read_bytes()
    current_chunks = tuple(
        data[offset : offset + len(chunk)]
        for offset, chunk in zip(offsets, patched_chunks)
    )
    expected_hash = state.get("original_file_sha256")

    # Make restore idempotent if the process stopped after replacing metadata
    # but before deleting the sidecars.
    if current_chunks == original_chunks:
        backup_removed = False
        if (
            backup_file.is_file()
            and (not expected_hash or _sha256_file(backup_file) == expected_hash)
            and (not expected_hash or _sha256(data) == expected_hash)
        ):
            backup_file.unlink(missing_ok=True)
            backup_removed = True
        state_file.unlink(missing_ok=True)
        return RestoreResult(
            metadata_path=metadata_path,
            state_removed=True,
            backup_removed=backup_removed,
        )

    for index, (current, chunk) in enumerate(
        zip(current_chunks, patched_chunks), start=1
    ):
        if current != chunk:
            raise PatchError(
                f"公钥第 {index} 段已不是当前补丁写入的内容；"
                "客户端可能已更新，拒绝覆盖"
            )

    restored = bytearray(data)
    for offset, original, target in zip(
        offsets, original_chunks, patched_chunks
    ):
        restored[offset : offset + len(target)] = original
    restored_bytes = bytes(restored)

    if expected_hash and _sha256(restored_bytes) != expected_hash:
        raise PatchError("恢复结果与状态文件记录的原始哈希不一致，拒绝写入")

    _atomic_write(metadata_path, restored_bytes)
    state_file.unlink(missing_ok=True)

    backup_removed = False
    if backup_file.is_file():
        if not expected_hash or _sha256_file(backup_file) == expected_hash:
            backup_file.unlink(missing_ok=True)
            backup_removed = True

    return RestoreResult(
        metadata_path=metadata_path,
        state_removed=True,
        backup_removed=backup_removed,
    )


def inspect_metadata(
    metadata_path: Path,
    public_pem: str | None = None,
) -> dict[str, Any]:
    """Return read-only status information for a metadata file."""
    metadata_path = Path(metadata_path).resolve()
    data = metadata_path.read_bytes()
    magic = int.from_bytes(data[:4], "little") if len(data) >= 4 else 0
    version = int.from_bytes(data[4:8], "little") if len(data) >= 8 else None

    official_matches = [
        len(_find_all(data, chunk, limit=3)) for chunk in OFFICIAL_CHUNKS
    ]
    result: dict[str, Any] = {
        "metadata_path": str(metadata_path),
        "size": len(data),
        "magic_ok": magic == METADATA_MAGIC,
        "metadata_version": version,
        "official_chunk_matches": official_matches,
    }

    if public_pem:
        target_chunks = split_public_key(public_pem)
        target_matches = [
            len(_find_all(data, chunk, limit=3)) for chunk in target_chunks
        ]
        result["target_chunk_matches"] = target_matches
        if official_matches == [1, 1, 1]:
            result["status"] = "official"
        elif target_matches == [1, 1, 1]:
            result["status"] = "patched"
        else:
            result["status"] = "unknown_or_mixed"
    elif official_matches == [1, 1, 1]:
        result["status"] = "official"
    else:
        result["status"] = "patched_or_unknown"

    return result


def _add_metadata_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--metadata",
        help="global-metadata.dat 的完整路径",
    )
    parser.add_argument(
        "--game-dir",
        help="游戏根目录，例如 D:\\YostarGames\\BlueArchive_JP",
    )


def _resolve_cli_key(public_key: str | None) -> str:
    if public_key:
        return load_public_pem(Path(public_key))
    for candidate in (DEFAULT_PUBLIC_KEY, DEFAULT_PRIVATE_KEY):
        if candidate.is_file():
            return load_public_pem(candidate)
    raise PatchError(
        f"未找到 4096-bit 密钥；请先运行 generate 或使用 --public-key 指定。"
        f" 默认位置: {DEFAULT_PUBLIC_KEY}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Blue Archive JP 4096-bit RSA 可恢复补丁工具"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate = subparsers.add_parser("generate", help="生成 4096-bit RSA 密钥对")
    generate.add_argument(
        "--private-key",
        default=str(DEFAULT_PRIVATE_KEY),
        help=f"私钥输出路径（默认: {DEFAULT_PRIVATE_KEY}）",
    )
    generate.add_argument(
        "--public-key",
        default=str(DEFAULT_PUBLIC_KEY),
        help=f"公钥输出路径（默认: {DEFAULT_PUBLIC_KEY}）",
    )
    generate.add_argument("--force", action="store_true", help="覆盖已有密钥")

    inspect = subparsers.add_parser("inspect", help="只读检查 metadata 状态")
    _add_metadata_options(inspect)
    inspect.add_argument("--public-key", help="用于检查的目标公钥或私钥 PEM")
    inspect.add_argument("--json", action="store_true", help="输出 JSON")

    patch = subparsers.add_parser("patch", help="应用 4096-bit RSA 公钥补丁")
    _add_metadata_options(patch)
    patch.add_argument(
        "--public-key",
        help="目标公钥或私钥 PEM；默认读取 ba_server/public.pem 或 private.pem",
    )
    patch.add_argument("--state", help="覆盖状态文件路径")
    patch.add_argument("--backup", help="覆盖完整备份路径")
    patch.add_argument("--dry-run", action="store_true", help="只扫描，不写入")

    restore = subparsers.add_parser("restore", help="恢复官方 metadata")
    _add_metadata_options(restore)
    restore.add_argument("--state", help="覆盖状态文件路径")
    restore.add_argument("--backup", help="覆盖完整备份路径")
    restore.add_argument(
        "--from-backup",
        action="store_true",
        help="忽略状态文件，直接用完整备份覆盖 metadata",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        if args.command == "generate":
            private_path, public_path = generate_key_pair(
                Path(args.private_key),
                Path(args.public_key),
                force=args.force,
            )
            print(f"[OK] 已生成 4096-bit 私钥: {private_path}")
            print(f"[OK] 已生成 4096-bit 公钥: {public_path}")
            return 0

        metadata_path = resolve_metadata_path(args.metadata, args.game_dir)

        if args.command == "inspect":
            public_pem = (
                load_public_pem(Path(args.public_key))
                if args.public_key
                else None
            )
            result = inspect_metadata(metadata_path, public_pem)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"Metadata: {result['metadata_path']}")
                print(f"Size: {result['size']} bytes")
                print(
                    f"IL2CPP version: {result['metadata_version']} "
                    f"(magic_ok={result['magic_ok']})"
                )
                print(f"Official chunk matches: {result['official_chunk_matches']}")
                if "target_chunk_matches" in result:
                    print(f"Target chunk matches: {result['target_chunk_matches']}")
                print(f"Status: {result['status']}")
            return 0

        if args.command == "patch":
            public_pem = _resolve_cli_key(args.public_key)
            result = patch_metadata(
                metadata_path,
                public_pem,
                state_path=args.state,
                backup_path=args.backup,
                dry_run=args.dry_run,
            )
            offsets = ", ".join(f"0x{value:X}" for value in result.offsets)
            if result.action == "dry_run":
                print(f"[DRY-RUN] 三段公钥均唯一匹配: {offsets}")
                print("[DRY-RUN] 未修改任何文件")
            elif result.action == "already_patched":
                print(f"[OK] 客户端已使用当前目标公钥: {offsets}")
                print(f"[OK] 状态文件: {result.state_path}")
                print(f"[OK] 完整备份: {result.backup_path}")
            else:
                print(f"[OK] 4096-bit RSA 公钥补丁已应用: {offsets}")
                print(f"[OK] 状态文件: {result.state_path}")
                print(f"[OK] 完整备份: {result.backup_path}")
            return 0

        if args.command == "restore":
            result = restore_metadata(
                metadata_path,
                state_path=args.state,
                backup_path=args.backup,
                from_backup=args.from_backup,
            )
            print(f"[OK] 已恢复官方 metadata: {result.metadata_path}")
            print(
                f"[OK] 状态文件已清理={result.state_removed}, "
                f"备份已清理={result.backup_removed}"
            )
            return 0

    except PatchError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
