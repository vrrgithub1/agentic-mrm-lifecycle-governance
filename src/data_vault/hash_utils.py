"""Deterministic SHA-256 hashing utilities for Data Vault 2.0 audit models.

Implements standard Data Vault 2.0 key normalization rules so Python trace
ingestors and Databricks SQL statements generate identical 64-character
SHA-256 hash keys (HK_*) and attribute hash diffs (HD_*).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any

NULL_SENTINEL = "-1"
DELIMITER = "^^"


def _normalize_business_key_part(value: Any) -> str:
    """Normalize a single business key component per DV 2.0 standards."""
    if value is None:
        return NULL_SENTINEL
    text = str(value).strip().upper()
    return text if text else NULL_SENTINEL


def _normalize_attribute_part(value: Any) -> str:
    """Normalize a descriptive attribute component (case-sensitive) for Hash Diff."""
    if value is None:
        return NULL_SENTINEL
    text = str(value).strip()
    return text if text else NULL_SENTINEL

def generate_hash_key(*key_parts: Any) -> str:
    """Generate a deterministic 64-char uppercase SHA-256 Hub or Link Hash Key.

    Args:
        *key_parts: One or more business key components (for Hubs) or foreign
            business key components (for Links).

    Returns:
        Uppercase hexadecimal SHA-256 digest string.

    Raises:
        ValueError: If no key parts are provided.
    """
    if not key_parts:
        raise ValueError("At least one business key component is required to generate a hash key.")

    normalized = DELIMITER.join(_normalize_business_key_part(part) for part in key_parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest().upper()


def generate_hash_diff(attributes: Sequence[Any]) -> str:
    """Generate a deterministic 64-char uppercase SHA-256 Satellite Hash Diff.

    Preserves case sensitivity for descriptive payload values while standardizing
    nulls and whitespace so unchanged records are skipped during insert-only loads.

    Args:
        attributes: Ordered sequence of descriptive satellite column values.

    Returns:
        Uppercase hexadecimal SHA-256 digest string.
    """
    normalized = DELIMITER.join(_normalize_attribute_part(attr) for attr in attributes)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest().upper()
