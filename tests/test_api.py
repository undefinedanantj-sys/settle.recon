"""Tests for Phase 12 — FastAPI coordinator with fan-out reconciliation."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from harness.api.server import app

client = TestClient(app)


def test_reconcile_endpoint_returns_200():
    response = client.post(
        "/reconcile",
        json={"account_id": "ACC-001", "gl_period": "2024-01"},
    )
    assert response.status_code == 200


def test_reconcile_response_has_run_id():
    response = client.post(
        "/reconcile",
        json={"account_id": "ACC-001", "gl_period": "2024-01"},
    )
    data = response.json()
    assert "run_id" in data
    assert data["run_id"].startswith("recon-2024-01-")
    assert data["account_id"] == "ACC-001"


def test_reconcile_requires_hitl_by_default():
    response = client.post(
        "/reconcile",
        json={"account_id": "ACC-002", "gl_period": "2024-02"},
    )
    data = response.json()
    assert data["requires_hitl"] is True
    assert data["certified"] is False
    assert len(data["audit_hash"]) == 16
