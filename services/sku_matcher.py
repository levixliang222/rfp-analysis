"""
sku_matcher.py — Cross-supplier SKU normalisation and matching.

Matching strategy (applied in order):
  1. Exact match after normalisation (uppercase, alphanum+hyphen only).
  2. Fuzzy match via rapidfuzz: score >= FUZZY_AUTO  → auto-merge.
  3. Fuzzy match: FUZZY_REVIEW <= score < FUZZY_AUTO → send batch to Claude.
  4. Anything remaining becomes its own canonical group.
"""

from __future__ import annotations

import re
from typing import Any

import anthropic
from rapidfuzz import fuzz

from services.models import SKUMatch, SupplierQuote, SupplierRow


FUZZY_AUTO = 90      # rapidfuzz score 0-100; at or above → auto-merge
FUZZY_REVIEW = 70    # at or above (and below FUZZY_AUTO) → ask Claude
CLAUDE_MIN_CONF = 0.80  # Claude confidence below this → keep separate, add flag


# ---------------------------------------------------------------------------
# Union-Find for grouping
# ---------------------------------------------------------------------------


class _UnionFind:
    def __init__(self, keys: list[str]) -> None:
        self._parent: dict[str, str] = {k: k for k in keys}

    def find(self, k: str) -> str:
        while self._parent[k] != k:
            self._parent[k] = self._parent[self._parent[k]]  # path compression
            k = self._parent[k]
        return k

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[rb] = ra

    def groups(self) -> dict[str, list[str]]:
        """Return canonical-root → list-of-members mapping."""
        result: dict[str, list[str]] = {}
        for k in self._parent:
            root = self.find(k)
            result.setdefault(root, []).append(k)
        return result


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------


def _normalize(sku: str) -> str:
    """Canonical key: uppercase, keep only alphanumerics and hyphens."""
    sku = sku.upper().strip()
    sku = re.sub(r"[^A-Z0-9\-]", "", sku)
    sku = re.sub(r"-+", "-", sku).strip("-")
    return sku


def _pick_canonical(originals: list[str]) -> str:
    """Choose the shortest (by normalised length) original SKU string as canonical."""
    return min(originals, key=lambda s: (len(_normalize(s)), s))


# ---------------------------------------------------------------------------
# Claude tool for ambiguous clusters
# ---------------------------------------------------------------------------


_SKU_GROUP_TOOL: dict[str, Any] = {
    "name": "report_sku_groups",
    "description": (
        "Given clusters of similar SKU codes from different suppliers, decide which "
        "clusters represent the same product and should be merged, and which are "
        "genuinely different products that should remain separate."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "groups": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "canonical_sku": {
                            "type": "string",
                            "description": "The SKU string to use as the canonical identifier.",
                        },
                        "member_skus": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "supplier_id": {"type": "string"},
                                    "sku": {"type": "string"},
                                },
                                "required": ["supplier_id", "sku"],
                            },
                        },
                        "confidence": {
                            "type": "number",
                            "description": "Confidence 0.0–1.0 that all members are the same product.",
                        },
                        "flags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Any concerns or ambiguities about this grouping.",
                        },
                    },
                    "required": ["canonical_sku", "member_skus", "confidence", "flags"],
                },
            }
        },
        "required": ["groups"],
    },
}


def _resolve_with_claude(
    ambiguous_pairs: list[tuple[str, str]],
    norm_to_originals: dict[str, list[tuple[str, str]]],  # norm_key -> [(sup_id, orig_sku)]
    client: anthropic.Anthropic,
) -> list[dict[str, Any]]:
    """
    Ask Claude to confirm or reject ambiguous fuzzy-match pairs.

    Each pair is presented as a two-supplier cluster. Claude returns merged
    groups with confidence scores.
    """
    cluster_lines = []
    for i, (a, b) in enumerate(ambiguous_pairs, 1):
        members_a = ", ".join(f"{s}:{o}" for s, o in norm_to_originals.get(a, []))
        members_b = ", ".join(f"{s}:{o}" for s, o in norm_to_originals.get(b, []))
        cluster_lines.append(f"Cluster {i}A: {members_a}")
        cluster_lines.append(f"Cluster {i}B: {members_b}")

    prompt = (
        "These SKU pairs were flagged by fuzzy matching as possibly referring to the same product. "
        "For each pair (A and B), decide whether they are the same product.\n\n"
        + "\n".join(cluster_lines)
        + "\n\nCall `report_sku_groups` with your decision. "
        "If a pair IS the same product, place both in one group with high confidence. "
        "If uncertain or clearly different, return them as separate single-member groups with low confidence."
    )

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        tools=[_SKU_GROUP_TOOL],
        tool_choice={"type": "tool", "name": "report_sku_groups"},
        messages=[{"role": "user", "content": prompt}],
    )

    tool_block = next((b for b in response.content if b.type == "tool_use"), None)
    if tool_block is None:
        raise ValueError("Claude response missing tool_use block in SKU resolution.")
    return tool_block.input["groups"]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def match_skus(
    quotes: list[SupplierQuote],
    *,
    api_client: anthropic.Anthropic | None = None,
) -> list[SKUMatch]:
    """
    Match SKUs across multiple supplier quotes into canonical groups.

    Args:
        quotes:     One SupplierQuote per supplier file.
        api_client: Injectable Anthropic client (for testing / DI).

    Returns:
        List of SKUMatch objects — one per canonical SKU across all suppliers.
    """
    client = api_client or anthropic.Anthropic()

    # ── Build per-normalised-key data ─────────────────────────────────────
    # norm_key -> [(supplier_id, original_sku, SupplierRow)]
    norm_index: dict[str, list[tuple[str, str, SupplierRow]]] = {}
    for quote in quotes:
        for row in quote.rows:
            key = _normalize(row.sku)
            if not key:
                continue
            norm_index.setdefault(key, []).append((quote.supplier_id, row.sku, row))

    all_keys = list(norm_index.keys())
    uf = _UnionFind(all_keys)

    # ── Pass 1: fuzzy scoring between all key pairs ───────────────────────
    ambiguous_pairs: list[tuple[str, str]] = []
    for i, key_a in enumerate(all_keys):
        for key_b in all_keys[i + 1:]:
            score = fuzz.token_sort_ratio(key_a, key_b)
            if score >= FUZZY_AUTO:
                uf.union(key_a, key_b)
            elif score >= FUZZY_REVIEW:
                ambiguous_pairs.append((key_a, key_b))

    # ── Pass 2: ask Claude about ambiguous pairs ──────────────────────────
    claude_flags: dict[tuple[str, str], list[str]] = {}
    claude_low_conf: set[tuple[str, str]] = set()

    if ambiguous_pairs:
        # Build lookup: norm_key -> [(supplier_id, orig_sku)] for the prompt
        norm_to_originals = {
            k: [(s, o) for s, o, _ in entries]
            for k, entries in norm_index.items()
        }
        try:
            groups = _resolve_with_claude(ambiguous_pairs, norm_to_originals, client)
            # Map member skus back to norm keys, then apply unions
            orig_to_norm = {
                orig_sku: nk
                for nk, entries in norm_index.items()
                for _, orig_sku, _ in entries
            }
            for group in groups:
                member_norms = [
                    orig_to_norm.get(_normalize(m["sku"]), _normalize(m["sku"]))
                    for m in group["member_skus"]
                ]
                if group["confidence"] >= CLAUDE_MIN_CONF and len(member_norms) > 1:
                    for nk in member_norms[1:]:
                        uf.union(member_norms[0], nk)
                else:
                    # Low confidence: keep separate, record flags
                    for pair in zip(member_norms, member_norms[1:]):
                        claude_low_conf.add(pair)
                        claude_flags[pair] = group.get("flags", [])
        except Exception:
            # If Claude call fails, fall back to keeping ambiguous pairs separate
            pass

    # ── Collapse Union-Find groups into SKUMatch objects ──────────────────
    canonical_groups = uf.groups()  # root_key -> [norm_keys]
    results: list[SKUMatch] = []

    for root, members in canonical_groups.items():
        # Gather all (supplier_id, orig_sku, row) tuples for this group
        all_entries: list[tuple[str, str, SupplierRow]] = []
        for nk in members:
            all_entries.extend(norm_index[nk])

        # One entry per supplier (last one wins if a supplier has duplicate SKUs)
        per_supplier: dict[str, tuple[str, SupplierRow]] = {}
        for sup_id, orig_sku, row in all_entries:
            per_supplier[sup_id] = (orig_sku, row)

        orig_skus = [orig for orig, _ in per_supplier.values()]
        canonical_sku = _pick_canonical(orig_skus)

        prices = {sid: row.unit_price for sid, (_, row) in per_supplier.items()}
        matched_skus = {sid: orig for sid, (orig, _) in per_supplier.items()}

        description = next(
            (row.description for _, row in per_supplier.values() if row.description),
            None,
        )
        qty = next(
            (row.qty for _, row in per_supplier.values() if row.qty is not None),
            None,
        )

        # Confidence: 1.0 for pure-exact groups, 0.85 if fuzzy was involved
        is_exact = len(set(_normalize(s) for s in orig_skus)) == 1
        confidence = 1.0 if is_exact else 0.85

        flags: list[str] = []
        if not is_exact:
            flags.append(
                f"Fuzzy-matched SKUs: {', '.join(sorted(set(orig_skus)))}"
            )

        results.append(
            SKUMatch(
                canonical_sku=canonical_sku,
                description=description,
                prices=prices,
                qty=qty,
                matched_skus=matched_skus,
                match_confidence=confidence,
                flags=flags,
            )
        )

    return results
