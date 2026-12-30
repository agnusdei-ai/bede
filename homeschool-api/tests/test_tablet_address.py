"""GET /pod/tablet-address: the address behind the tablet link and QR code."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config import settings
from core.deps import require_parent
from routers.pod import router


@pytest.mark.parametrize("cors, expected", [
    # What setup writes: with a home address, on a school hostname, with none.
    ("https://localhost,https://192.168.1.20,http://ui:80", "https://192.168.1.20"),
    ("https://localhost,https://bede.school.org,http://ui:80", "https://bede.school.org"),
    ("https://localhost,http://ui:80", None),
    ("https://127.0.0.1,https://[::1],https://a.localhost", None),
    ("https://localhost,https://192.168.1.20:8443", "https://192.168.1.20:8443"),
])
def test_the_address_is_one_a_tablet_can_open(monkeypatch, cors, expected):
    monkeypatch.setattr(settings, "cors_origins", cors)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_parent] = lambda: {"role": "parent"}
    assert TestClient(app).get("/pod/tablet-address").json() == {"origin": expected}
