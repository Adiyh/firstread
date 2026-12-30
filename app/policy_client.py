import httpx

from app.config import settings


class PolicyClient:
    def __init__(self, http: httpx.Client):
        self.http = http

    def read(self, reference: str) -> dict | None:
        response = self.http.get(f"/records/{reference}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def create(self, reference: str, payload: dict) -> dict:
        response = self.http.post("/records", json={"reference": reference, "payload": payload})
        if response.status_code == 409:  # A retry after a lost reply: it is already there.
            return self.read(reference)
        response.raise_for_status()
        return response.json()


def get_policy_client():
    with httpx.Client(
        base_url=settings.policy_api_url,
        headers={"X-API-Key": settings.policy_api_key},
        timeout=5,
    ) as http:
        yield PolicyClient(http)
