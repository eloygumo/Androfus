"""AndroVault — AES-256-GCM encrypted file & folder vault (.avlt)."""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import zipfile

MAGIC_GCM = b"ANDROVAULT1\x00"
MAGIC_OSSL = b"ANDROVAULT2\x00"
PBKDF2_ITERS = 600_000

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    HAS_CRYPTOGRAPHY = True
except ImportError:
    AESGCM = None  # type: ignore[assignment,misc]
    HAS_CRYPTOGRAPHY = False


class VaultError(ValueError):
    """Raised on vault decryption/authentication failure."""


def _derive_key(password: str, salt: bytes) -> bytes:
    if not password:
        raise VaultError("La contraseña del Vault no puede estar vacía.")
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS, dklen=32)


def _pack_source(source_path: str) -> tuple[bytes, bool, str]:
    """Return `(payload_bytes, is_dir_archive, original_name)`."""
    if os.path.isdir(source_path):
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tf:
            zip_path = tf.name
        try:
            base_name = os.path.basename(os.path.abspath(source_path))
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for root, _dirs, files in os.walk(source_path):
                    for f in files:
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, source_path)
                        zf.write(full, arcname=rel)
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
    """Encrypt a file or folder into a `.avlt` AndroVault archive."""
    raw_bytes, is_dir, orig_name = _pack_source(source_path)
    name_bytes = orig_name.encode("utf-8")
    # Inner envelope: 1B is_dir flag + 2B name length + UTF-8 original name + payload
    envelope = struct.pack(">?H", is_dir, len(name_bytes)) + name_bytes + raw_bytes

    os.makedirs(os.path.dirname(os.path.abspath(dest_avlt)), exist_ok=True)
    if HAS_CRYPTOGRAPHY and AESGCM is not None:
        salt = os.urandom(16)
        nonce = os.urandom(12)
        key = _derive_key(password, salt)
        ct = AESGCM(key).encrypt(nonce, envelope, MAGIC_GCM)
        with open(dest_avlt, "wb") as out:
            out.write(MAGIC_GCM + salt + nonce + ct)
        cipher = "AES-256-GCM"
    else:
        proc = subprocess.run(
            ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", str(PBKDF2_ITERS), "-salt", "-pass", f"pass:{password}"],
            input=envelope,
            capture_output=True,
        )
        if proc.returncode != 0:
            raise VaultError(f"OpenSSL falló al cifrar: {proc.stderr.decode('utf-8', errors='replace')}")
        with open(dest_avlt, "wb") as out:
            out.write(MAGIC_OSSL + proc.stdout)
        cipher = "AES-256-CBC-PBKDF2"

    return {
        "vault": dest_avlt,
        "cipher": cipher,
        "is_folder": is_dir,
        "original_name": orig_name,
        "vault_size": os.path.getsize(dest_avlt),
    }


def decrypt_from_vault(vault_path: str, output_dir: str, password: str) -> dict[str, object]:
    """Decrypt a `.avlt` vault back into `output_dir`, verifying integrity & password."""
    if not os.path.isfile(vault_path):
        raise FileNotFoundError(f"Archivo Vault no encontrado: {vault_path}")
    with open(vault_path, "rb") as fh:
        blob = fh.read()

    if len(blob) < len(MAGIC_GCM) + 4:
        raise VaultError("Archivo .avlt corrupto o demasiado corto.")

    magic = blob[: len(MAGIC_GCM)]
    if magic == MAGIC_GCM:
        if not HAS_CRYPTOGRAPHY or AESGCM is None:
            raise VaultError("Instala python3-cryptography para abrir vaults AES-256-GCM.")
        salt = blob[12:28]
        nonce = blob[28:40]
        ct = blob[40:]
        key = _derive_key(password, salt)
        try:
            envelope = AESGCM(key).decrypt(nonce, ct, MAGIC_GCM)
        except Exception as exc:
            raise VaultError("Contraseña incorrecta o archivo .avlt manipulado.") from exc
    elif magic == MAGIC_OSSL:
        proc = subprocess.run(
            ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", str(PBKDF2_ITERS), "-pass", f"pass:{password}"],
            input=blob[len(MAGIC_OSSL) :],
            capture_output=True,
        )
        if proc.returncode != 0:
            raise VaultError("Contraseña incorrecta o archivo .avlt inválido.")
        envelope = proc.stdout
    else:
        raise VaultError("Formato no reconocido: no es un archivo AndroVault (.avlt).")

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
