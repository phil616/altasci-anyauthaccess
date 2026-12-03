"""One registration document shared by downloads and offline QR transfer."""

import json

import segno


def enrollment_transfer(enrollment, manifest, origin, issuer, username):
    bundle = {
        "type": "anyauth.enrollment.v1",
        **enrollment,
        "server_url": origin,
        "issuer": issuer,
        "trusted_keys": manifest,
        "username": username,
    }
    payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"))
    try:
        qr = segno.make_qr(payload, error="m", encoding="utf-8", eci=True)
    except segno.DataOverflowError:
        return {
            **bundle,
            "qr_code": None,
            "qr_error": "绑定信息超过单个二维码容量，请在 Android 中导入下载的 JSON 文件。",
        }
    return {**bundle, "qr_code": qr.png_data_uri(scale=6, border=4), "qr_error": None}
