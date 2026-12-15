# 情绪分析校准决策记录

**Date:** 2026-12-03
**Plan:** `docs/plans/0001__2026-12-03__implementation_plan__sentiment-calibration.md`

## Trigger

The Lei Jun report rated a positive post about receiving a staff gift and thanking Lei Jun as `-1.00`.

## Evidence

- The saved report identifies `雷` as the only matched sentiment word.
- Running the saved post through `RuleAnalyzer` reproduces `sentiment=-1.0`.
- `NEGATIVE_WORDS` contains the ambiguous single-character entry `雷`; the analyzer counts every substring occurrence, including names such as `雷军` and `雷总`.
- The configured LLM is disabled in the sample config, so changing its prompt alone would not fix the observed failure.

## Decisions

- Fix the offline analyzer as well as the optional LLM path.
- Keep API/report model shapes stable and retain an offline fallback.
- Treat repeated instances of the same lexical cue as one post-level cue to prevent duplicated search snippets from saturating the score.
- Use explicit score anchors; only assign near-extreme sentiment when strong, target-directed evidence supports it.
- Third-party models/services are permitted, but remain opt-in; do not send post text externally by default.
- Use dependency-free unit tests and mocked LLM responses so verification is deterministic.

## Expected Verification

The captured text must no longer be negative, with a moderate positive score acceptable; clear negative, neutral, negated, and duplicate-text controls must retain sensible classifications. Invalid LLM responses must leave the rule result intact.
