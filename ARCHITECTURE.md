# Architecture Record · Day 24 · Track 3

This implementation uses deterministic rules. Every factual conclusion comes from case-scoped MCP evidence; the complaint is used only to select which claim to check.

## 1. System overview

`day24 run` loads one input case, records `case_received`, and calls `solve_case`. The coordinator assigns focused lookup tasks to the order/item, payment, shipment, refund, and policy specialists. Each specialist uses the shared `ResilientGateway`, which validates evidence, applies bounded retries and idempotent caching, and returns server-issued references. The coordinator assembles the schema output. The verifier checks basic financial and evidence invariants and records `verification_completed`; the CLI validates the output, writes it, and records `case_finalized`.

```text
Input → coordinator → scoped specialists → policy decision → verifier → output
                         ↕ MCP gateway                         ↕ trace
```

## 2. Agent ownership

| Actor | Input | Responsibility | Tools / handoff |
| --- | --- | --- | --- |
| Coordinator | Case input | Chooses the referenced order, delegates lookups, combines evidence, and emits the final object | No MCP tool calls of its own; receives specialist handoffs |
| Order/item agent | Referenced order ID | Confirms order exists and gathers item/seller/price/shipping-limit facts | `get_order`, `get_order_items`; returns evidence refs and source data |
| Payment agent | Referenced order ID | Compares captured payments with item plus freight total and authorization IDs | `get_payments`; returns payment references and reconciliation signals |
| Shipment agent | Referenced order ID and item limits | Determines delivery delay and whether carrier handoff missed the shipping limit | `get_shipment`; returns timestamps and carrier ID |
| Refund agent | Referenced order ID | Checks processing state and payment-side refund failures | `get_refunds`; returns refund state |
| Policy agent | Candidate issue/topic | Retrieves applicable policy and records the selected rule | `get_policy`; returns policy evidence and decision code |
| Verifier | Draft output and used evidence refs | Checks evidence linkage and refund arithmetic; prevents unsupported completion | No tools; emits `PASS` or a safe insufficient-evidence result |

Tool calls always include the input `case_id` and IDs supplied by the case or retrieved MCP evidence. No agent extracts a guessed entity ID from customer prose.

## 3. Agent communication

The coordinator gives each specialist the case ID and the referenced order ID. Specialists return the MCP evidence object, including its server-issued `evidence_ref`, then emit a `handoff` with a short decision code. The current workflow is sequential, so there are no duplicate concurrent assignments or handoff loops. Gateway failures are returned as unavailable outcomes and lead to investigation rather than fabricated facts. Trace events record actor, target, tool, decision code, and evidence references only; they do not contain customer message text or private reasoning.

## 4. Evidence lifecycle

The MCP client validates every response against the evidence contract. The workflow adds a reference to the output only after a successful response and emits `tool_result_consumed` for that same reference. Evidence remains local to one `solve_case` invocation; the CLI clears gateway cache entries after finalizing each case. A result with `data.found == false` is evidence of absence and is handled as insufficient evidence. If an essential tool or policy call fails, the workflow returns `insufficient_evidence` with only references actually received for that case.

## 5. Failure policy

| Failure | Retry? | Fallback | Trace event/code |
| --- | --- | --- | --- |
| MCP timeout, network error, 5xx, or 429 | Up to 3 attempts with exponential backoff and jitter in `ResilientGateway` | If an essential source is still unavailable, `needs_investigation`; do not infer missing values | Specialist `handoff` = `SOURCE_UNAVAILABLE`; verifier event for completed result |
| Entity not found | No; gateway negative-caches permanent errors | Use a successful `found=false` evidence response as absence; otherwise insufficient evidence | `EVIDENCE_RECEIVED` or `SOURCE_UNAVAILABLE` |
| Invalid evidence response | No; reject response | No conclusion from rejected data | `SOURCE_UNAVAILABLE` |
| LLM error | Not applicable; this workflow does not call an LLM | Deterministic evidence and policy rules | Not applicable |
| Source conflict | No | Query `get_policy(topic="data_sources")`, select the preferred source, and record field, both sources, selected source, and resolution code | `policy_decided` plus `data_conflicts` in output |
| Invalid specialist result / failed invariant | No | Safe `insufficient_evidence`, zero refund, manual review | `verification_completed` = `PASS` only for a consistent draft |

Retries are bounded and idempotency keys include case ID, tool, and arguments. A missing or conflicting value is never filled with customer-provided guesses.

## 6. Verification invariants

Before finalization, the workflow ensures every output reference came from an MCP response consumed in this case; every cited response has a trace event; the order ID comes from the case input; financial lines sum to `recommended_refund_brl` to two decimal places; confidence stays within the schema range; and uncertainty yields `needs_investigation` with no speculative refund. The CLI then applies the complete output and trace JSON Schemas. The submission verifier separately checks audit provenance and cross-case ownership.

## 7. Reproducibility

The workflow has no LLM provider, random sampling, or parallel execution. Its behavior is determined by the case input, MCP responses, policy evidence, and checked-in Python code. Runtime retry jitter is supplied by the resilience layer. Reproduction uses Python 3.11+, the pinned project dependencies, the released case and world data, a local MCP server, and `day24 run --note <condition>`. Never store the API key in source, report, or trace.
