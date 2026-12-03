import base64
import json
from datetime import datetime, timedelta, timezone

from anyauth.protocol.crypto import generate_key, public_hash, public_pem, random_token
from anyauth.server.web.enrollment import enrollment_transfer


def transfer(keys=1):
    origin = "https://auth.example.test"
    entries = []
    for _ in range(keys):
        pem = public_pem(generate_key())
        entries.append({"kid": public_hash(pem), "public_key_pem": pem})
    return enrollment_transfer(
        {
            "enrollment_id": "fbef40aa-c87b-47eb-8c10-d218e184f16e",
            "subject_id": "a9a0e194-4c1d-4b38-a1e0-3f7753c07479",
            "enrollment_token": random_token(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        },
        {"issuer": "anyauth", "public_url": origin, "keys": entries},
        origin,
        "anyauth",
        "测试用户",
    )


def test_qr_image_and_json_share_complete_registration_document():
    result = transfer()
    assert result["type"] == "anyauth.enrollment.v1"
    assert result["qr_code"].startswith("data:image/png;base64,")
    assert base64.b64decode(result["qr_code"].split(",", 1)[1]).startswith(b"\x89PNG\r\n\x1a\n")
    assert result["qr_error"] is None
    bundle = {k: v for k, v in result.items() if k not in ("qr_code", "qr_error")}
    decoded = json.loads(json.dumps(bundle, ensure_ascii=False))
    assert decoded["trusted_keys"]["public_url"] == decoded["server_url"]
    assert "BEGIN PUBLIC KEY" in decoded["trusted_keys"]["keys"][0]["public_key_pem"]


def test_many_rotation_keys_preserve_json_import_if_qr_capacity_is_exceeded():
    result = transfer(keys=16)
    assert result["qr_code"] is None
    assert "JSON" in result["qr_error"]
    assert len(result["trusted_keys"]["keys"]) == 16
    assert result["enrollment_token"]
