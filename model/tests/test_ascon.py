# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

import re
from pathlib import Path

from model.ascon import Core, Perm, Word, decrypt, encrypt, run, xof128

VECTORS = Path(__file__).parent / "vectors"


def official(name):
    """One dictionary of byte strings for each vector of an official file."""
    for part in (VECTORS / name).read_text().split("\n\n"):
        fields = dict(re.findall(r"^(\w+) = *(\w*)$", part, re.M))
        if fields:
            del fields["Count"]
            yield {key: bytes.fromhex(value) for key, value in fields.items()}


def test_all_xof128_vectors():
    vectors = [*official("LWC_XOF_KAT_128_512.txt")]
    assert len(vectors) == 1025
    for v in vectors:
        assert run(xof128(v["Msg"], 64)) == v["MD"]


def test_all_aead128_vectors():
    vectors = [*official("LWC_AEAD_KAT_128_128.txt")]
    assert len(vectors) == 1089
    for v in vectors:
        assert run(encrypt(v["Key"], v["Nonce"], v["AD"], v["PT"])) == v["CT"]
        assert run(decrypt(v["Key"], v["Nonce"], v["AD"], v["CT"])) == v["PT"]


def test_any_changed_byte_is_noticed():
    key, nonce, ad, text = bytes(range(16)), bytes(range(16, 32)), b"header", b"seventeen bytes.."
    sealed = run(encrypt(key, nonce, ad, text))
    for i in range(len(sealed)):
        wrong = bytearray(sealed)
        wrong[i] ^= 0x80
        assert run(decrypt(key, nonce, ad, bytes(wrong))) is None
    assert run(decrypt(key, nonce, b"Header", sealed)) is None


def test_word_returns_the_old_row():
    core = Core()
    assert core.do(Word(2, 0xF0, True)) == 0
    assert core.do(Word(2, 0xFF)) == 0xF0
    assert core.do(Word(2)) == 0x0F
    core.do(Perm(12))
    assert all(core.state)
