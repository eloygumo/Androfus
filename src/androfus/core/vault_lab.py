"""AndroVault Ultra — Double-layer Androfus-exclusive encrypted vault (.avlt).

Uses a proprietary Androfus container format unreadable natively on Windows, macOS, or Android:
- Hybrid KDF: memory-hard Scrypt(N=32768, r=8, p=1) XOR PBKDF2-HMAC-SHA512(200,000 + Androfus pepper)
- Cascade AEAD: zlib compression + random padding -> ChaCha20-Poly1305 (K1) -> AES-256-GCM (K2)
- Still supports decrypting legacy `.avlt` v1 containers seamlessly.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import struct
import subprocess
import tempfile
import zipfile
import zlib

MAGIC_ULTRA_V2 = b"\xAF\x56\x32\x91\x0E\x77\xC3\x42\xAD\xF5\x02\xFE"
MAGIC_GCM_V1 = b"ANDROVAULT1\x00"
MAGIC_OSSL_V1 = b"ANDROVAULT2\x00"
ANDROFUS_PEPPER = b"::ANDROFUS-LINUX-VAULT-ONLY-V2::eloygumo::"
PBKDF2_ITERS_V1 = 600_000
PBKDF2_ITERS_V2 = 200_000

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    HAS_ULTRA_CRYPTO = True
except ImportError:
    AESGCM = None  # type: ignore[assignment,misc]
    ChaCha20Poly1305 = None  # type: ignore[assignment,misc]
    Scrypt = None  # type: ignore[assignment,misc]
    HAS_ULTRA_CRYPTO = False


class VaultError(ValueError):
    """Raised on vault decryption, authentication, or password failure."""


def _derive_ultra_keys(password: str, salt: bytes) -> tuple[bytes, bytes]:
    if not password:
        raise VaultError("La contraseña del Vault no puede estar vacía.")
    if not HAS_ULTRA_CRYPTO or Scrypt is None:
        raise VaultError("Se requiere 'python3-cryptography' para AndroVault Ultra.")

    pwd_bytes = password.encode("utf-8")
    k_scrypt = Scrypt(salt=salt, length=64, n=2**15, r=8, p=1).derive(pwd_bytes)
    k_pbkdf2 = hashlib.pbkdf2_hmac("sha512", pwd_bytes + ANDROFUS_PEPPER, salt, PBKDF2_ITERS_V2, dklen=64)
    combined = bytes(a ^ b for a, b in zip(k_scrypt, k_pbkdf2))
    return combined[:32], combined[32:]


def _derive_v1_key(password: str, salt: bytes) -> bytes:
    if not password:
        raise VaultError("La contraseña del Vault no puede estar vacía.")
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS_V1, dklen=32)


def _pack_source(source_path: str) -> tuple[bytes, bool, str]:
    if os.path.isdir(source_path):
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tf:
            zip_path = tf.name
        try:
            base_name = os.path.basename(os.path.abspath(source_path))
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for root, _dirs, files in os.walk(source_path):
                    for f in files:
                        full = os.path.join(root, f)
                        zf.write(full, arcname=os.path.relpath(full, source_path))
            with open(zip_path, "rb") as fh:
                return fh.read(), True, base_name
        finally:
            if os.path.exists(zip_path):
                os.remove(zip_path)

    if not os.path.isfile(source_path):
        raise FileNotFoundError(f"Ruta no encontrada: {source_path}")
    with open(source_path, "rb") as fh:
        return fh.read(), False, os.path.basename(source_path)


def encrypt_to_vault(source_path: str, dest_avlt: str, password: str) -> dict[str, object]:
    """Encrypt a file or folder into an Androfus-only Double-Cascade `.avlt` v2 container."""
    raw_bytes, is_dir, orig_name = _pack_source(source_path)
    name_bytes = orig_name.encode("utf-8")
    envelope = struct.pack(">?H", is_dir, len(name_bytes)) + name_bytes + raw_bytes

    os.makedirs(os.path.dirname(os.path.abspath(dest_avlt)), exist_ok=True)
    if HAS_ULTRA_CRYPTO and AESGCM is not None and ChaCha20Poly1305 is not None:
        salt = os.urandom(32)
        nonce1 = os.urandom(12)
        nonce2 = os.urandom(12)
        k1, k2 = _derive_ultra_keys(password, salt)

        compressed = zlib.compress(envelope, level=6)
        pad_len = secrets.randbelow(256) + 32
        padded_inner = struct.pack(">H", pad_len) + os.urandom(pad_len) + compressed

        inner_ct = ChaCha20Poly1305(k1).encrypt(nonce1, padded_inner, MAGIC_ULTRA_V2)
        outer_ct = AESGCM(k2).encrypt(nonce2, inner_ct, MAGIC_ULTRA_V2 + salt + nonce1)

        with open(dest_avlt, "wb") as out:
            out.write(MAGIC_ULTRA_V2 + salt + nonce1 + nonce2 + outer_ct)
        cipher = "AndroVault-Ultra-v2 (Scrypt+PBKDF2-SHA512 / ChaCha20-Poly1305 + AES-256-GCM)"
    else:
        proc = subprocess.run(
            ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", str(PBKDF2_ITERS_V1), "-salt", "-pass", f"pass:{password}"],
            input=envelope,
            capture_output=True,
        )
        if proc.returncode != 0:
            raise VaultError(f"OpenSSL falló al cifrar: {proc.stderr.decode('utf-8', errors='replace')}")
        with open(dest_avlt, "wb") as out:
            out.write(MAGIC_OSSL_V1 + proc.stdout)
        cipher = "AES-256-CBC-PBKDF2"

    return {
        "vault": dest_avlt,
        "cipher": cipher,
        "is_folder": is_dir,
        "original_name": orig_name,
        "vault_size": os.path.getsize(dest_avlt),
    }


def decrypt_from_vault(vault_path: str, output_dir: str, password: str) -> dict[str, object]:
    """Decrypt an AndroVault Ultra v2 (or legacy v1) `.avlt` archive back into `output_dir`."""
    if not os.path.isfile(vault_path):
        raise FileNotFoundError(f"Archivo Vault no encontrado: {vault_path}")
    with open(vault_path, "rb") as fh:
        blob = fh.read()

    if len(blob) < 16:
        raise VaultError("Archivo .avlt corrupto o demasiado corto.")

    magic = blob[:12]
    if magic == MAGIC_ULTRA_V2:
        if not HAS_ULTRA_CRYPTO or AESGCM is None or ChaCha20Poly1305 is None:
            raise VaultError("Instala python3-cryptography para abrir contenedores AndroVault Ultra.")
        if len(blob) < 12 + 32 + 12 + 12 + 32:
            raise VaultError("Contenedor AndroVault Ultra truncado.")
        salt = blob[12:44]
        nonce1 = blob[44:56]
        nonce2 = blob[56:68]
        outer_ct = blob[68:]
        k1, k2 = _derive_ultra_keys(password, salt)
        try:
            inner_ct = AESGCM(k2).decrypt(nonce2, outer_ct, MAGIC_ULTRA_V2 + salt + nonce1)
            padded_inner = ChaCha20Poly1305(k1).decrypt(nonce1, inner_ct, MAGIC_ULTRA_V2)
            pad_len = struct.unpack(">H", padded_inner[:2])[0]
            envelope = zlib.decompress(padded_inner[2 + pad_len :])
        except Exception as exc:
            raise VaultError("Contraseña incorrecta o contenedor AndroVault manipulado.") from exc
    elif magic == MAGIC_GCM_V1:
        if not HAS_ULTRA_CRYPTO or AESGCM is None:
            raise VaultError("Instala python3-cryptography para abrir vaults v1.")
        salt, nonce, ct = blob[12:28], blob[28:40], blob[40:]
        key = _derive_v1_key(password, salt)
        try:
            envelope = AESGCM(key).decrypt(nonce, ct, MAGIC_GCM_V1)
        except Exception as exc:
            raise VaultError("Contraseña incorrecta o archivo .avlt manipulado.") from exc
    elif magic == MAGIC_OSSL_V1:
        proc = subprocess.run(
            ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", str(PBKDF2_ITERS_V1), "-pass", f"pass:{password}"],
            input=blob[len(MAGIC_OSSL_V1) :],
            capture_output=True,
        )
        if proc.returncode != 0:
            raise VaultError("Contraseña incorrecta o archivo .avlt inválido.")
        envelope = proc.stdout
    else:
        raise VaultError("Formato no reconocido: solo Androfus puede descifrar archivos .avlt.")

    if len(envelope) < 3:
        raise VaultError("Cabecera interna del Vault inválida.")
    is_dir, name_len = struct.unpack(">?H", envelope[:3])
    orig_name = os.path.basename(envelope[3 : 3 + name_len].decode("utf-8", errors="replace")) or "restored"
    payload = envelope[3 + name_len :]

    os.makedirs(output_dir, exist_ok=True)
    target = os.path.join(output_dir, orig_name)

    if is_dir:
        os.makedirs(target, exist_ok=True)
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tf:
            tf.write(payload)
            zip_path = tf.name
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                for member in zf.infolist():
                    dest_member = os.path.abspath(os.path.join(target, member.filename))
                    if not dest_member.startswith(os.path.abspath(target) + os.sep) and dest_member != os.path.abspath(target):
                        raise VaultError("Ruta peligrosa detectada dentro del archivo comprimido.")
                zf.extractall(target)
        finally:
            if os.path.exists(zip_path):
                os.remove(zip_path)
    else:
        with open(target, "wb") as out:
            out.write(payload)

    return {"output": target, "is_folder": is_dir, "original_name": orig_name}
