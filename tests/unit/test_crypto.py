import json
import time

import jwt
import pytest

from anyauth.protocol.crypto import (
    b64,
    digest,
    generate_key,
    load_public,
    public_hash,
    public_pem,
    sign,
    verify,
)
from anyauth.server.web.auth import hash_password, verify_password


def test_real_es256_and_public_fingerprint():
    key = generate_key()
    pem = public_pem(key)
    now = int(time.time())
    payload = {"typ": "3a.request.v1", "iss": "3a-mvp", "iat": now, "exp": now + 60}
    token = sign(payload, key)
    assert verify(token, load_public(pem), "3a.request.v1", issuer="3a-mvp") == payload
    assert len(public_hash(pem)) == len(digest(token)) == 43
    with pytest.raises(jwt.InvalidSignatureError):
        verify(token, generate_key().public_key(), "3a.request.v1")
    with pytest.raises(ValueError):
        verify(token, key.public_key(), "3a.grant.v1")
    header, _, signature = token.split(".")
    tampered = (
        header + "." + b64(json.dumps({**payload, "action": "evil"}).encode()) + "." + signature
    )
    with pytest.raises(jwt.InvalidSignatureError):
        verify(tampered, key.public_key(), "3a.request.v1")


@pytest.mark.parametrize("algorithm", ["none", "HS256"])
def test_algorithm_confusion(algorithm):
    token = jwt.encode(
        {"typ": "3a.proof.v1"}, "" if algorithm == "none" else "x" * 64, algorithm=algorithm
    )
    with pytest.raises(jwt.InvalidAlgorithmError):
        verify(token, generate_key().public_key(), "3a.proof.v1")


def test_scrypt_password():
    password = "correct test password 8392"
    a, b = hash_password(password), hash_password(password)
    assert a != b
    assert password not in a
    assert verify_password(password, a)
    assert not verify_password("incorrect", a)


def test_clock_skew_does_not_extend_expiry_or_nbf():
    key = generate_key()
    payload = {"typ": "3a.proof.v1", "iat": 105, "exp": 150}
    assert verify(sign(payload, key), key.public_key(), "3a.proof.v1", now=100) == payload
    for changed in [{"iat": 106}, {"iat": 90, "exp": 100}, {"nbf": 101}]:
        with pytest.raises(ValueError):
            verify(sign(payload | changed, key), key.public_key(), "3a.proof.v1", now=100)
