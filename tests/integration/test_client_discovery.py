import uuid

from anyauth.server.models import AccessClient, Subject
from tests.integration.test_production import production as production


def test_application_discovery_uses_token_and_returns_only_authorized_enabled_users(production):
    p = production
    with p.sessions.begin() as session:
        foreign = Subject(username="unrelated", display_name="Unrelated")
        disabled = Subject(username="disabled-user", display_name="Disabled", enabled=False)
        session.add_all([foreign, disabled])
        session.flush()
        session.get(AccessClient, uuid.UUID(p.client_id)).allowed_subjects = [
            p.subject_id,
            str(disabled.id),
        ]
    assert p.http.get("/api/v1/client").status_code == 401
    assert p.http.get("/api/v1/client", headers=p.device.headers).status_code == 401
    response = p.http.get("/api/v1/client", headers={"Authorization": "Bearer " + p.token})
    assert response.status_code == 200
    data = response.json()
    assert data["client_id"] == p.client_id
    assert data["actions"] == ["documents.publish"]
    assert [subject["id"] for subject in data["subjects"]] == [p.subject_id]
    assert data["trusted_keys"]["issuer"] == p.settings.server_issuer
    assert data["trusted_keys"]["public_url"] == p.settings.public_url
    assert (
        data["trusted_keys"]["keys"][0]["public_key_pem"]
        == p.settings.server_public_key.read_text()
    )
    assert p.token not in response.text and p.device.token not in response.text
