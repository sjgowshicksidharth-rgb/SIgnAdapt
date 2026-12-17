from typing import Dict, List


def _levenshtein(ref: List[str], hyp: List[str]) -> int:
    n, m = len(ref), len(hyp)
    dp = list(range(m + 1))
    for i in range(1, n + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, m + 1):
            cur = dp[j]
            if ref[i - 1] == hyp[j - 1]:
                dp[j] = prev
            else:
                dp[j] = 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return dp[m]


def compute_sequence_metrics(
    references: List[List[str]],
    hypotheses: List[List[str]],
) -> Dict[str, float]:
    """Compute token-level Word Error Rate (WER) and exact sequence match rate."""
    if not references:
        raise ValueError("references cannot be empty.")
    total_edits = 0
    total_ref_tokens = 0
    exact_matches = 0

    for ref, hyp in zip(references, hypotheses):
        total_edits += _levenshtein(ref, hyp)
        total_ref_tokens += max(1, len(ref))
        if ref == hyp:
            exact_matches += 1

    wer = total_edits / max(1, total_ref_tokens)
    exact_rate = exact_matches / len(references)
    return {
        "sample_count": len(references),
        "wer": round(float(wer), 4),
        "exact_sequence_match": round(float(exact_rate), 4),
    }
