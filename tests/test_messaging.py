"""Tests for the messaging module — idempotency keys, S3Ref, compute_variance."""
from __future__ import annotations

import pytest
from decimal import Decimal

from harness.workflows.recon import (
    S3Ref,
    ComputeVarianceInput,
    ComputeVarianceOutput,
    compute_variance,
    make_idempotency_key,
    MATERIALITY_THRESHOLD,
)


def test_idempotency_key_is_deterministic() -> None:
    key1 = make_idempotency_key("run-1", "extract", "extract_gl", {"account": "ACC-1"})
    key2 = make_idempotency_key("run-1", "extract", "extract_gl", {"account": "ACC-1"})
    assert key1 == key2
    assert len(key1) == 64  # SHA-256 hex


def test_idempotency_key_differs_on_different_args() -> None:
    key1 = make_idempotency_key("run-1", "extract", "extract_gl", {"account": "ACC-1"})
    key2 = make_idempotency_key("run-1", "extract", "extract_gl", {"account": "ACC-2"})
    assert key1 != key2


def test_s3ref_round_trip() -> None:
    ref = S3Ref(bucket="recon-statements", key="ACC-1001/2024-01", sha256="abc123")
    uri = ref.to_uri()
    assert uri.startswith("ref://")
    parsed = S3Ref.from_uri(uri)
    assert parsed.bucket == ref.bucket
    assert parsed.key == ref.key
    assert parsed.sha256 == ref.sha256


@pytest.mark.asyncio
async def test_compute_variance_zero_no_hitl() -> None:
    result = await compute_variance(
        ComputeVarianceInput(
            run_id="r1", account_id="ACC-1", gl_balance="10000.00", bank_balance="10000.00"
        )
    )
    assert result.variance == "0"
    assert not result.requires_investigation
    assert not result.requires_hitl


@pytest.mark.asyncio
async def test_compute_variance_small_diff_no_hitl() -> None:
    result = await compute_variance(
        ComputeVarianceInput(
            run_id="r1", account_id="ACC-1", gl_balance="10000.00", bank_balance="9500.00"
        )
    )
    assert Decimal(result.variance) == Decimal("500.00")
    assert result.requires_investigation
    assert not result.requires_hitl


@pytest.mark.asyncio
async def test_compute_variance_large_diff_requires_hitl() -> None:
    result = await compute_variance(
        ComputeVarianceInput(
            run_id="r1", account_id="ACC-1", gl_balance="20000.00", bank_balance="10000.00"
        )
    )
    assert Decimal(result.variance) == Decimal("10000.00")
    assert result.requires_hitl  # > $5,000 materiality threshold
