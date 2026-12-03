"""Opt-in Android Keystore ↔ Python JWS wire test on a disposable emulator.

ANYAUTH_ANDROID_SERIAL=emulator-5580 uv run pytest -q tests/integration/test_android.py
The selected emulator's debug app enrollment is cleared by the test.
"""

import base64
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from anyauth.protocol.crypto import digest, random_token
from anyauth.sdk import AccessSDK
from anyauth.server.models import AccessClient, Device, Subject
from anyauth.server.web.auth import create_account


@pytest.mark.parametrize("level", ["confirm", "password", "bio"])
def test_android_keystore_real_wire_approval(env, level):
    serial = os.getenv("ANYAUTH_ANDROID_SERIAL")
    if not serial:
        pytest.skip("Opt in with ANYAUTH_ANDROID_SERIAL on a disposable emulator")
    if not serial.startswith("emulator-"):
        pytest.fail("This test only supports disposable emulators; it clears debug credentials")
    pin = os.getenv("ANYAUTH_ANDROID_SYSTEM_PIN", "")
    if level == "password" and not (pin.isdigit() and 4 <= len(pin) <= 16):
        pytest.skip("Set ANYAUTH_ANDROID_SYSTEM_PIN for the disposable emulator")
    if level == "bio" and os.getenv("ANYAUTH_ANDROID_BIOMETRIC") != "1":
        pytest.skip("Enroll an emulator fingerprint and set ANYAUTH_ANDROID_BIOMETRIC=1")
    adb = str(Path(os.getenv("ANDROID_HOME", Path.home() / "Android/Sdk")) / "platform-tools/adb")
    android = Path("clients/android")
    for apk in [
        "app/build/outputs/apk/debug/app-debug.apk",
        "app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk",
    ]:
        subprocess.run(
            [adb, "-s", serial, "install", "-r", str(android / apk)],
            check=True,
            capture_output=True,
            timeout=60,
        )
    android_api = int(
        subprocess.check_output(
            [adb, "-s", serial, "shell", "getprop", "ro.build.version.sdk"], text=True
        ).strip()
    )
    if android_api >= 37:
        subprocess.run(
            [
                adb,
                "-s",
                serial,
                "shell",
                "pm",
                "grant",
                "com.altasci.aaa.authenticator.debug",
                "android.permission.ACCESS_LOCAL_NETWORK",
            ],
            check=True,
            capture_output=True,
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    subprocess.run(
        [adb, "-s", serial, "reverse", f"tcp:{port}", f"tcp:{port}"],
        check=True,
        capture_output=True,
    )
    settings = env.settings.model_copy(
        update={"server_issuer": "anyauth-wire-test", "enable_mock_authentication": False}
    )
    token = random_token()
    web_password = random_token()
    with env.sessions.begin() as session:
        subject = Subject(username="android-wire", display_name="Wire test")
        session.add(subject)
        session.flush()
        create_account(session, subject, web_password)
        client = AccessClient(
            name="wire-publisher",
            token_hash=digest(token),
            allowed_subjects=[str(subject.id)],
            allowed_actions=["documents.publish"],
            allowed_methods=["approval", "password", "biometric"],
            allowed_assurances=["device_key"],
        )
        session.add(client)
        session.flush()
        subject_id, client_id = str(subject.id), str(client.id)
    origin = f"http://127.0.0.1:{port}"
    child_env = {
        **os.environ,
        "APP_ENV": "test",
        "ENABLE_MOCK_AUTHENTICATION": "false",
        "ANDROID_REQUIRE_KEY_ATTESTATION": "false",
        "DATABASE_URL": settings.database_url,
        "SERVER_ISSUER": settings.server_issuer,
        "SERVER_PRIVATE_KEY": str(settings.server_private_key),
        "SERVER_PUBLIC_KEY": str(settings.server_public_key),
        "PUBLIC_URL": "",
        "WEB_ORIGINS": json.dumps([origin]),
    }
    artifacts = Path("test-results")
    artifacts.mkdir(exist_ok=True)
    with (artifacts / "android-server.log").open("w") as log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "anyauth.server.asgi:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
            ],
            env=child_env,
            stdout=log,
            stderr=log,
        )
        native = None
        try:
            for _ in range(100):
                try:
                    if (
                        httpx.get(origin + "/healthz", timeout=0.5, trust_env=False).status_code
                        == 200
                    ):
                        break
                except httpx.HTTPError:
                    pass
                assert server.poll() is None, "Server failed: see android-server.log"
                time.sleep(0.1)
            else:
                pytest.fail("Server startup timed out")
            # Obtain exactly the document and QR a logged-in Web user receives.
            with httpx.Client(base_url=origin, trust_env=False) as browser:
                headers = {"Origin": origin, "X-AnyAuth-Request": "browser"}
                login = browser.post(
                    "/web/api/auth/login",
                    json={"username": "android-wire", "password": web_password},
                    headers=headers,
                )
                assert login.status_code == 200, login.text
                headers["X-CSRF-Token"] = login.json()["csrf_token"]
                binding = browser.post(
                    "/web/api/enrollments", json={"password": web_password}, headers=headers
                )
                assert binding.status_code == 201, binding.text
                data = binding.json()
            qr_png = base64.b64decode(data.pop("qr_code").split(",", 1)[1])
            assert data.pop("qr_error") is None
            encoded = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
            qr_encoded = base64.urlsafe_b64encode(qr_png).decode().rstrip("=")
            # Base64 arguments avoid shell interpolation of JSON and PEM newlines by adb.
            native = subprocess.Popen(
                [
                    adb,
                    "-s",
                    serial,
                    "shell",
                    "am",
                    "instrument",
                    "-w",
                    "-r",
                    "-e",
                    "class",
                    "com.altasci.aaa.authenticator.NetworkApprovalTest",
                    "-e",
                    "test_auth_level",
                    level,
                    "-e",
                    "enrollment_bundle_b64",
                    encoded,
                    "-e",
                    "enrollment_qr_b64",
                    qr_encoded,
                    "com.altasci.aaa.authenticator.debug.test/androidx.test.runner.AndroidJUnitRunner",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            last_prompt = 0.0

            def drive_system_prompt():
                nonlocal last_prompt
                if level == "confirm" or time.monotonic() - last_prompt < 1.5:
                    return
                window = subprocess.run(
                    [adb, "-s", serial, "shell", "dumpsys", "window"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout
                if not any(
                    "mCurrentFocus=" in line
                    and any(
                        name in line
                        for name in (
                            "BiometricPrompt",
                            "ConfirmDeviceCredential",
                            "ConfirmLockPassword",
                            "ConfirmLockPattern",
                        )
                    )
                    for line in window.splitlines()
                ):
                    return
                last_prompt = time.monotonic()
                if level == "password":
                    subprocess.run(
                        [
                            adb,
                            "-s",
                            serial,
                            "shell",
                            "input",
                            "keyevent",
                            *[str(int(digit) + 7) for digit in pin],
                            "66",
                        ],
                        capture_output=True,
                        check=True,
                        timeout=5,
                    )
                else:
                    for state in (["touch", "1"], ["remove"]):
                        subprocess.run(
                            [adb, "-s", serial, "emu", "finger", *state],
                            capture_output=True,
                            check=True,
                            timeout=5,
                        )

            for _ in range(150):
                drive_system_prompt()
                with env.sessions() as session:
                    device = session.scalar(select(Device).where(Device.subject_id == subject.id))
                if device:
                    break
                if native.poll() is not None:
                    pytest.fail(native.communicate()[0])
                time.sleep(0.2)
            else:
                pytest.fail("Android enrollment timed out")
            sdk = AccessSDK(
                origin,
                client_id,
                token,
                settings.server_public_key.read_text(),
                issuer=settings.server_issuer,
                allow_insecure=True,
            )
            saved = sdk.create(
                subject_id,
                "documents.publish",
                title="Publish wire test",
                req=level,
                context={"document_id": "wire-test"},
            )
            for _ in range(150):
                drive_system_prompt()
                if sdk.status(saved["request_id"])["status"] == "approved":
                    break
                time.sleep(0.2)
            else:
                pytest.fail("Android approval timed out")
            granted = sdk.consume(saved)
            grant = sdk.verify_grant(granted["grant_jws"], saved)
            assert grant["assurance"] == "device_key"
            assert (
                grant["method"]
                == {"confirm": "approval", "password": "password", "bio": "biometric"}[level]
            )
            assert grant["auth_level"] == level
            output, _ = native.communicate(timeout=40)
            (artifacts / f"android-network-{level}-test.txt").write_text(output)
            assert native.returncode == 0 and "OK (1 test)" in output, output
        finally:
            if native and native.poll() is None:
                native.terminate()
                native.communicate(timeout=10)
            server.terminate()
            server.wait(timeout=10)
            subprocess.run(
                [adb, "-s", serial, "reverse", "--remove", f"tcp:{port}"],
                capture_output=True,
                check=False,
            )
