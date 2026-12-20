"""Authenticated storage messages over the shared AS2 uSLAM topics."""
import base64
import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

COMMAND = "as2storage/"
REPLY = "AS2STORAGE "
BLOCK = 8192
WINDOW = 8
HEADER = struct.Struct(">16sIBQ")  # request id, block in window, status, total bytes


def seal(cipher, prefix, payload):
    nonce = os.urandom(12)
    encrypted = cipher.encrypt(nonce, payload, prefix.encode())
    return prefix + base64.b64encode(nonce + encrypted).decode("ascii")


def unseal(cipher, prefix, text):
    if not isinstance(text, str) or len(text) > 14000 or not text.startswith(prefix):
        return None
    try:
        raw = base64.b64decode(text[len(prefix):], validate=True)
        if len(raw) < 28:
            return None
        return cipher.decrypt(raw[:12], raw[12:], prefix.encode())
    except (ValueError, InvalidTag):
        return None


def load_key(path):
    return AESGCM(path.read_bytes())
