"""
Derives a 0–100 quality score and algorithmic complexity hints from analysis metrics.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ScoreBreakdown:
    """Explains how the final score was computed (for transparency / debugging)."""

    base: float
    nesting_penalty: float
    long_function_penalty: float
    warning_penalty: float
    smell_penalty: float
    final_score: float


def estimate_algorithmic_complexity(max_loop_nesting: int) -> dict[str, Any]:
    """
    Map maximum loop nesting depth to a human-readable Big-O style estimate.

    Assumes each loop is over an input-sized collection (typical interview / review heuristic).
    Depth 0 → O(1); 1 → O(n); 2 → O(n²); k → O(n^k).
    """
    if max_loop_nesting <= 0:
        return {
            "label": "O(1)",
            "description": "No nested loops detected at the analyzed depth; constant or linear "
            "non-loop work only (heuristic).",
            "nesting_depth": 0,
        }
    if max_loop_nesting == 1:
        return {
            "label": "O(n)",
            "description": "Single loop level: typical linear scan over a collection.",
            "nesting_depth": 1,
        }
    if max_loop_nesting == 2:
        return {
            "label": "O(n²)",
            "description": "Two nested loop levels: quadratic behavior if both iterate over "
            "input-sized sequences.",
            "nesting_depth": 2,
        }
    power = max_loop_nesting
    return {
        "label": f"O(n^{power})",
        "description": f"{max_loop_nesting} levels of nested loops suggest polynomial time "
        f"O(n^{max_loop_nesting}) if each level scales with input size.",
        "nesting_depth": max_loop_nesting,
    }


def compute_quality_score(
    *,
    max_loop_nesting: int,
    long_function_count: int,
    warning_count: int,
    smell_count: int,
) -> ScoreBreakdown:
    """
    Aggregate score from 0–100. Higher is better.

    Penalties are tuned to be interpretable: nesting and long functions hit structure;
    many warnings drag the score down quickly but cap total deduction.
    """
    base = 100.0
    nesting_penalty = min(30.0, max_loop_nesting * 4.0)
    long_function_penalty = min(25.0, long_function_count * 5.0)
    warning_penalty = min(40.0, warning_count * 3.0)
    smell_penalty = min(20.0, smell_count * 2.0)

    raw = (
        base
        - nesting_penalty
        - long_function_penalty
        - warning_penalty
        - smell_penalty
    )
    final_score = max(0.0, min(100.0, round(raw, 1)))
    return ScoreBreakdown(
        base=base,
        nesting_penalty=nesting_penalty,
        long_function_penalty=long_function_penalty,
        warning_penalty=warning_penalty,
        smell_penalty=smell_penalty,
        final_score=final_score,
    )
