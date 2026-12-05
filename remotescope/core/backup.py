"""Exportar e importar conexões num arquivo protegido por senha (.rsbackup).

Formato: b"RSBK1" + sal (16 bytes) + nonce (12 bytes) + dados cifrados com AES-256-GCM.
A chave sai da senha com scrypt (n=2^15, r=8, p=1). Os dados são um JSON com as conexões e,
se o usuário quiser, as senhas guardadas no chaveiro.
"""
import hashlib
import json
import os
import time

MAGIC = b"RSBK1"
EXT = ".rsbackup"


class BackupError(Exception):
    pass


def _key(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024,
                          dklen=32)


def _aes():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as e:  # pragma: no cover - vem junto com o paramiko
        raise BackupError("A biblioteca de criptografia não está disponível.") from e
    return AESGCM


def export(path, connections, password, passwords=None):
    """Grava o backup. connections: lista de Connection; passwords: {id: senha} (opcional)."""
    if not password:
        raise BackupError("Escolha uma senha para proteger o arquivo.")
    data = {"format": "remotescope-backup", "version": 1, "created": time.time(),
            "connections": [c.to_dict() for c in connections],
            "passwords": passwords or {}}
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    salt, nonce = os.urandom(16), os.urandom(12)
    blob = _aes()(_key(password, salt)).encrypt(nonce, raw, MAGIC)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(MAGIC + salt + nonce + blob)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return len(connections)


def load(path, password):
    """Lê o backup e devolve (lista de Connection, {id: senha})."""
    from .profiles import Connection
    try:
        with open(path, "rb") as f:
            blob = f.read()
    except OSError as e:
        raise BackupError(f"Não foi possível abrir o arquivo: {e.strerror or e}") from e
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28 + 16:
        raise BackupError("Este arquivo não é um backup do RemoteScope.")
    salt = blob[len(MAGIC):len(MAGIC) + 16]
    nonce = blob[len(MAGIC) + 16:len(MAGIC) + 28]
    try:
        raw = _aes()(_key(password, salt)).decrypt(nonce, blob[len(MAGIC) + 28:], MAGIC)
    except Exception as e:  # noqa: BLE001 - InvalidTag = senha errada ou arquivo alterado
        raise BackupError("Senha errada ou arquivo corrompido.") from e
    data = json.loads(raw.decode("utf-8"))
    if data.get("format") != "remotescope-backup":
        raise BackupError("Este arquivo não é um backup do RemoteScope.")
    conns = [Connection.from_dict(d) for d in data.get("connections", [])]
    pw = {k: v for k, v in (data.get("passwords") or {}).items() if isinstance(v, str)}
    return conns, pw


def merge(store, conns):
    """Junta as conexões do backup à lista: mesma conexão (mesmo id) é atualizada, as outras entram como novas.
    Devolve (novas, atualizadas)."""
    known = {c.id: i for i, c in enumerate(store.items)}
    new, updated = [], []
    for c in conns:
        if c.id in known:
            store.items[known[c.id]] = c
            updated.append(c)
        else:
            store.items.append(c)
            new.append(c)
    store.save()
    return new, updated
