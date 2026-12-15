# 情绪分析校准实施计划

**Status:** In Progress
**Current Phase:** 3 (Implementation)
**Date:** 2026-12-03

## Workflow State

- **Research:** Local code and the captured Lei Jun report inspected; the analyzer references expected by the installed skill package (`shared/workflow.md`, shared plan template) are not present, so this plan follows the workflow contract provided in the skill instructions.
- **Brainstorming Summary:** User selected a hybrid fix covering the default rule analyzer and optional LLM analyzer. Third-party services/libraries are permitted, but external analysis remains opt-in; the existing configurable OpenAI-compatible service is the first LLM path to calibrate.
- **Verification:** Python syntax checks and standard-library regression tests; run the Lei Jun case through `RuleAnalyzer` and require it not be classified as strongly negative.
- **Locked contracts:** Keep `AnalyzedPost` and report/API shapes unchanged; malformed or untrusted LLM outputs fall back to the rule score; no network calls in tests; preserve offline default behavior.

## Outcome

Prevent contextual/entity-name tokens such as “雷” in “雷军/雷总” from driving a post to -1.00, and improve sentiment calibration across both rule and LLM analysis paths.

## Recommended Approach: Calibrated Hybrid Analyzer

Keep the offline rule analyzer as the dependable baseline while correcting ambiguous-token matching, repeated evidence accumulation, and common contextual polarity cues. Strengthen the optional LLM prompt to identify the sentiment target, account for context and negation, use explicit score anchors, and require evidence for extreme scores; validate model outputs before applying them. Add a regression suite with the captured post and positive, negative, neutral, negated, and repeated-content examples. Third-party services remain allowed but are not made mandatory or called by default.

This addresses the observed default-mode defect. Prompt-only changes would not affect the current rule path; an LLM-only design would add latency and require external configuration while weakening offline behavior.

## Files to Modify

- `src/taxonomy.py` — Remove ambiguous single-character polarity entries and add context-bearing phrases needed by the regression example.
- `src/analyzer.py` — Improve phrase scoring and duplicate-hit calibration; rewrite the LLM sentiment prompt and validate structured output and extreme scores.
- `tests/test_sentiment.py` — Add standard-library regression tests for the captured post and polarity/calibration boundaries.
- `README.md` — Briefly document analyzer behavior and the fact that extreme sentiment scores require strong textual evidence.

## Implementation Tasks

1. **Capture the failure and define calibration tests**
   - Files: `tests/test_sentiment.py`
   - Verification: `py -B -m unittest discover -s tests -v`
   - Risk: Existing code fails the captured regression, as expected.
2. **Correct offline rule scoring**
   - Files: `src/taxonomy.py`, `src/analyzer.py`
   - Verification: Regression examples classify gratitude/welfare language as non-negative; explicit negative and neutral examples retain their polarity.
   - Risk: Removing ambiguous short tokens may reduce recall for colloquial slang; retain meaningful multi-character compounds and test their behavior.
3. **Calibrate LLM prompt and response application**
   - Files: `src/analyzer.py`
   - Verification: Mocked LLM responses confirm clear positive content is not accepted as -1.00 without explicit negative evidence; malformed values fall back to the rule result.
   - Risk: Provider output formats vary; preserve compatibility with the current JSON contract and safe fallback.
4. **Document and run end-to-end checks**
   - Files: `README.md`
   - Verification: Run all unit tests, syntax-check Python files, and reproduce the screenshot text through the selected analyzer path.
   - Risk: No separate existing test framework is installed; use Python's standard `unittest`.

## Verification Strategy

Use deterministic tests so results do not depend on network access or an LLM provider. Cover the exact Lei Jun post, explicit praise and criticism, neutral text, negation, and duplicate snippets. Mock the LLM boundary to test prompt/response calibration and fallback; finish with syntax checks and an end-to-end local analysis of the captured text.

## Key Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Broadly removing short tokens suppresses legitimate slang | MEDIUM | Keep compound expressions such as “暴雷/爆雷” and add explicit boundary tests. |
| LLM can still return an extreme score inconsistent with the text | HIGH | Require explicit extreme-score evidence in the prompt and validate confidence/rationale before overriding the rule baseline. |
| Phrase scoring can overvalue duplicated search snippets | MEDIUM | Limit repeated identical evidence and test repeated title/snippet content. |

## Out of Scope

- Making an external sentiment model/service mandatory or sending posts to it by default.
- Changing data collection sources, time-window filtering, or report layout.
- Guaranteeing human-level interpretation of sarcasm without usable contextual evidence.

## Open Questions

- None. User confirmed the hybrid approach and explicitly allowed third-party methods where accuracy justifies them.

## Approach Decision

**Selected:** Calibrated Hybrid Analyzer
**User modifications:** Third-party services/libraries are permitted; keep them optional and do not transmit text externally by default.
**Confirmed:** 2026-12-03
