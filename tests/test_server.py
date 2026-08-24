"""
HTTP surface.

Uses FastAPI's TestClient, so no real server and no network. Focused on the
security-relevant behaviour: validation, headers, and error handling.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from timemachine.server.app import CAPSULES, app

client = TestClient(app)


class TestPages:
    def test_homepage_renders_the_form(self):
        response = client.get("/")
        assert response.status_code == 200
        assert "Where should we take you back to?" in response.text

    def test_health_reports_configuration(self):
        body = client.get("/health").json()
        assert body["status"] == "ok"
        assert body["tools_available"] > 5

    def test_security_headers_are_present(self):
        headers = client.get("/").headers
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]

    def test_no_openapi_schema_is_exposed(self):
        assert client.get("/openapi.json").status_code == 404


class TestValidation:
    def test_rejects_malformed_json(self):
        response = client.post(
            "/api/generate", content=b"{not json", headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 400

    def test_rejects_oversized_body(self):
        response = client.post("/api/generate", content=b"x" * 20000)
        assert response.status_code == 413

    def test_rejects_a_year_before_birth(self):
        response = client.post(
            "/api/generate",
            json={"location": "Katy, Texas", "birthday": "2001-03-14", "year": 1995},
        )
        assert response.status_code == 422
        assert "born" in response.json()["detail"]

    def test_rejects_missing_fields(self):
        assert client.post("/api/generate", json={"location": "Katy, Texas"}).status_code == 422


class TestCapsuleLookup:
    def test_unknown_id_is_404(self):
        assert client.get("/capsule/doesnotexist").status_code == 404

    @pytest.mark.parametrize("bad_id", ["../../etc/passwd", "a" * 100, "id;rm -rf"])
    def test_malformed_ids_are_rejected(self, bad_id):
        assert client.get(f"/capsule/{bad_id}").status_code in (404, 400)

    def test_serves_a_stored_capsule(self, sample_capsule):
        CAPSULES["test-capsule-id"] = sample_capsule
        try:
            html = client.get("/capsule/test-capsule-id")
            assert html.status_code == 200
            assert "Rolling in the Deep" in html.text

            data = client.get("/capsule/test-capsule-id.json")
            assert data.status_code == 200
            assert data.json()["age"] == 10
        finally:
            CAPSULES.pop("test-capsule-id", None)


class TestExactDateField:
    """The optional exact-date pin comes through the API correctly."""

    def test_blank_date_is_accepted_as_null(self):
        """The form sends null for an empty date input; that must not 422."""
        response = client.post(
            "/api/generate",
            json={
                "location": "Katy, Texas",
                "birthday": "2001-03-14",
                "year": 2011,
                "exact_date": None,
            },
        )
        # 503 = validation passed, we just have no API key in the test env.
        assert response.status_code == 503

    def test_mismatched_year_is_rejected(self):
        response = client.post(
            "/api/generate",
            json={
                "location": "Katy, Texas",
                "birthday": "2001-03-14",
                "year": 2011,
                "exact_date": "2012-06-11",
            },
        )
        assert response.status_code == 422
        assert "asked for" in response.json()["detail"]
