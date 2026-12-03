# Android attestation trust anchors

Public certificates retrieved on 2026-11-30 from Google's official JSON endpoint:
https://android.googleapis.com/attestation/root

These static files are used only when an operator explicitly enables ANDROID_REQUIRE_KEY_ATTESTATION. Default authentication does not use an external attestation authority. The source URL above is provenance, not a runtime download endpoint. No revocation endpoint or snapshot is used.

These are public CA certificates, not AnyAuth signing keys. Keep private signing keys outside this directory. Root replacement is an operator trust-policy change; the service never accepts roots supplied in an enrollment as authoritative.

SHA-256 certificate fingerprints (DER):

- android-root-1.pem: cedb1cb6dc896ae5ec797348bce9286753c2b38ee71ce0fbe34a9a1248800dfc
- android-root-2.pem: 6d9db4ce6c5c0b293166d08986e05774a8776ceb525d9e4329520de12ba4bcc0

Verification guidance: https://developer.android.com/privacy-and-security/security-key-attestation
