from __future__ import annotations

"""Evidence-grounded coordinator and specialist workflow for one L3A case."""

from datetime import date, datetime
from typing import Any

from .fallback import insufficient_evidence_output
from .resilience import ResilientGateway
from .trace import TraceWriter


def _time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _money(value: Any) -> float:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


def _policy_value(policy: dict[str, Any], *names: str, default: Any = None) -> Any:
    """Find a policy setting without assuming one particular nesting convention."""
    names = {name.lower() for name in names}
    for key, value in policy.items():
        if key.lower() in names:
            return value
        if isinstance(value, dict):
            found = _policy_value(value, *names, default=None)
            if found is not None:
                return found
    return default


async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
) -> dict[str, Any]:
    """Coordinate scoped agents; all factual fields come from MCP evidence."""
    cid = case["case_id"]
    order_ids = list(dict.fromkeys(case.get("referenced_order_ids") or []))
    # The released L3A set is scoped to one referenced order. Avoid guessing entity IDs
    # from the customer's message: that could trigger a scope violation.
    oid = order_ids[0]
    refs: list[str] = []
    consumed_refs: set[str] = set()

    def assign(agent: str, code: str) -> None:
        trace.emit(case_id=cid, event_type="task_assigned", actor="coordinator",
                   target=agent, decision_code=code)

    def consumed(agent: str, tool: str, ev: dict[str, Any]) -> None:
        ref = ev["evidence_ref"]
        if ref not in consumed_refs:
            refs.append(ref)
            consumed_refs.add(ref)
            trace.emit(case_id=cid, event_type="tool_result_consumed", actor=agent,
                       tool_name=tool, evidence_refs=[ref])

    def handoff(agent: str, code: str) -> None:
        trace.emit(case_id=cid, event_type="handoff", actor=agent, target="coordinator",
                   decision_code=code)

    def investigate(reason: str) -> dict[str, Any]:
        trace.emit(case_id=cid, event_type="verification_completed", actor="verifier",
                   decision_code=reason[:80], evidence_refs=refs[:30],
                   attributes={"fallback": True})
        return insufficient_evidence_output(cid, reason=reason, evidence_refs=refs)

    if not order_ids:
        return investigate("NO_REFERENCED_ORDER")

    async def lookup(agent: str, tool: str, **args: str) -> dict[str, Any] | None:
        assign(agent, tool.upper())
        outcome = await gateway.try_call(tool, case_id=cid, **args)
        if not outcome.ok or outcome.evidence is None:
            handoff(agent, "SOURCE_UNAVAILABLE")
            return None
        consumed(agent, tool, outcome.evidence)
        handoff(agent, "EVIDENCE_RECEIVED")
        return outcome.evidence

    order_ev = await lookup("order-agent", "get_order", order_id=oid)
    if order_ev is None:
        return investigate("ORDER_SOURCE_UNAVAILABLE")
    order = order_ev["data"]
    if not order.get("found", True):
        return investigate("ORDER_NOT_FOUND")

    items_ev = await lookup("order-agent", "get_order_items", order_id=oid)
    pay_ev = await lookup("payment-agent", "get_payments", order_id=oid)
    ship_ev = await lookup("shipment-agent", "get_shipment", order_id=oid)
    refund_ev = await lookup("refund-agent", "get_refunds", order_id=oid)
    items = (items_ev or {}).get("data", {}).get("items", [])
    payments = (pay_ev or {}).get("data", {}).get("payments", [])
    shipment = (ship_ev or {}).get("data", {})
    refunds = (refund_ev or {}).get("data", {}).get("refunds", [])
    message = str(case.get("customer_message", "")).lower()

    # Determine a candidate class from signals, then test it against source evidence.
    status = str(order.get("order_status", "")).lower()
    captured = [p for p in payments if str(p.get("status", "captured")).lower() in
                {"captured", "approved", "paid", "success", "succeeded"}]
    paid = sum(_money(p.get("payment_value", p.get("value"))) for p in captured)
    goods_total = sum(_money(i.get("price")) + _money(i.get("freight_value")) for i in items)
    auth_groups: dict[str, list[dict[str, Any]]] = {}
    for payment in captured:
        auth_groups.setdefault(str(payment.get("authorization_id", payment.get("payment_reference", ""))), []).append(payment)
    duplicated = any(len(group) > 1 and len({ _money(p.get("payment_value", p.get("value"))) for p in group}) == 1
                     for group in auth_groups.values())
    overpaid = paid > goods_total + 0.01 and goods_total > 0
    split = len(captured) > 1 and not duplicated and not overpaid and abs(paid - goods_total) <= 0.05
    delivered_at = _time(shipment.get("delivered_at") or order.get("order_delivered_customer_date"))
    estimate = _time(shipment.get("estimated_delivery_date") or order.get("order_estimated_delivery_date"))
    late = bool(delivered_at and estimate and delivered_at.date() > estimate.date())
    handover = _time(shipment.get("handed_to_carrier_at") or order.get("order_delivered_carrier_date"))
    limits = [_time(i.get("shipping_limit_date")) for i in items]
    latest_limit = max((v for v in limits if v), default=None)
    seller_late = bool(late and handover and latest_limit and handover > latest_limit)
    failed_refund = any(str(r.get("status", "")).lower() in {"failed", "rejected", "error"} for r in refunds)
    pending_refund = any(str(r.get("status", "")).lower() in {"pending", "processing", "initiated"} for r in refunds)
    complaint_payment = any(w in message for w in ("charged", "charge", "payment", "paid", "refund", "debit"))
    complaint_delivery = any(w in message for w in ("late", "delay", "delivered", "delivery", "shipment"))

    if failed_refund:
        issue, topic = "refund_failed", "refund_sla"
    elif pending_refund:
        issue, topic = "refund_pending", "refund_sla"
    elif status in {"canceled", "cancelled"} and paid > 0:
        issue, topic = "canceled_order_paid", "refund"
    elif status in {"unavailable", "out_of_stock"} and paid > 0:
        issue, topic = "unavailable_order_paid", "refund"
    elif duplicated:
        issue, topic = "duplicate_charge", "payments"
    elif overpaid:
        issue, topic = "payment_mismatch", "payments"
    elif split:
        issue, topic = "valid_split_payment", "payments"
    elif late:
        issue, topic = ("late_delivery_seller" if seller_late else "late_delivery_logistics"), "late_delivery"
    elif complaint_delivery or complaint_payment:
        issue, topic = "unsupported_claim", ("late_delivery" if complaint_delivery else "payments")
    else:
        issue, topic = "insufficient_evidence", "data_sources"

    # A missing tool response leaves the affected question unresolved. Preserve real refs,
    # but do not turn a partial view into a definitive finding.
    missing_required = ((topic == "payments" and pay_ev is None) or
                        (topic in {"refund", "refund_sla"} and refund_ev is None) or
                        (topic == "late_delivery" and ship_ev is None) or items_ev is None)
    if missing_required:
        return investigate("REQUIRED_EVIDENCE_UNAVAILABLE")

    policy_ev = await lookup("policy-agent", "get_policy", topic=topic)
    if policy_ev is None:
        return investigate("POLICY_UNAVAILABLE")
    policy = policy_ev["data"]
    # Resolve conflicting delivery timestamps according to the data_sources policy.
    conflicts: list[dict[str, Any]] = []
    data_source_policy: dict[str, Any] | None = None
    order_delivered = _time(order.get("order_delivered_customer_date"))
    ship_delivered = _time(shipment.get("delivered_at"))
    if order_delivered and ship_delivered and order_delivered != ship_delivered:
        ds_ev = await lookup("policy-agent", "get_policy", topic="data_sources")
        if ds_ev:
            data_source_policy = ds_ev["data"]
            field_policy = _policy_value(data_source_policy, "delivered_at", "delivery_timestamp", default={})
            selected = str(_policy_value(field_policy if isinstance(field_policy, dict) else data_source_policy,
                                         "selected_source", "preferred_source", "source", default="shipment"))
            selected = selected.lower()
            if "order" in selected:
                delivered_at = order_delivered
            else:
                delivered_at = ship_delivered
            conflicts.append({"field": "delivered_at", "sources": ["order", "shipment"],
                              "selected_source": "order" if "order" in selected else "shipment",
                              "resolution_code": "POLICY_PREFERRED_SOURCE"})

    if topic == "late_delivery":
        late = bool(delivered_at and estimate and delivered_at.date() > estimate.date())
        seller_late = bool(late and handover and latest_limit and handover > latest_limit)
        issue = ("late_delivery_seller" if seller_late else "late_delivery_logistics") if late else "unsupported_claim"
    trace.emit(case_id=cid, event_type="policy_decided", actor="policy-agent",
               decision_code=issue.upper(), evidence_refs=[policy_ev["evidence_ref"]])

    # If the policy names an explicit decision for this issue, use its action / amount.
    rule: Any = _policy_value(policy, issue, issue.upper(), default={})
    if not isinstance(rule, dict):
        rule = {}
    actions_value = _policy_value(rule, "resolution_actions", "actions", "recommended_actions",
                                  default=_policy_value(policy, "resolution_actions", "actions", default=[]))
    if isinstance(actions_value, str):
        actions_value = [actions_value]
    actions = [str(a)[:80] for a in (actions_value or []) if a][:8]
    if not actions:
        actions = ["ESCALATE_TO_MANUAL_REVIEW"]

    refund_amount = 0.0
    reason_code = issue.upper()
    if issue in {"canceled_order_paid", "unavailable_order_paid", "duplicate_charge", "payment_mismatch"}:
        amount = _policy_value(rule, "refund_brl", "recommended_refund_brl", "refund_amount_brl", "amount_brl")
        if amount is None:
            amount = _policy_value(policy, "refund_brl", "recommended_refund_brl", "refund_amount_brl")
        # Refund amounts must be policy-derived, never inferred solely from the complaint
        # or a generic arithmetic heuristic.
        if amount is None:
            return investigate("POLICY_HAS_NO_REFUND_AMOUNT")
        refund_amount = _money(amount)
        cap = _policy_value(rule, "max_refund_brl", "refund_cap_brl")
        if cap is not None:
            refund_amount = min(refund_amount, _money(cap))
        reason_code = str(_policy_value(rule, "reason_code", default=issue.upper()))[:80]

    if issue == "refund_failed":
        responsible = [{"party_type": "payment_provider", "party_id": None}]
    elif issue == "late_delivery_seller":
        responsible = [{"party_type": "seller", "party_id": items[0].get("seller_id") if items else None}]
    elif issue == "late_delivery_logistics":
        responsible = [{"party_type": "logistics_provider", "party_id": shipment.get("carrier_id")}]
    elif issue in {"duplicate_charge", "payment_mismatch"}:
        responsible = [{"party_type": "payment_provider", "party_id": None}]
    elif issue in {"canceled_order_paid", "unavailable_order_paid"}:
        responsible = [{"party_type": "platform", "party_id": None}]
    else:
        responsible = [{"party_type": "unknown", "party_id": None}]

    # Unsupported claims require an actual contradiction in the queried source. If none was
    # established, downgrade to investigation rather than treating absence as disproof.
    if issue == "unsupported_claim" and not ((complaint_delivery and delivered_at and estimate and delivered_at.date() <= estimate.date()) or
                                                (complaint_payment and paid <= goods_total + 0.01)):
        issue = "insufficient_evidence"
    confidence = 0.88 if issue not in {"insufficient_evidence", "refund_pending"} else 0.35
    status_out = "needs_investigation" if issue in {"insufficient_evidence", "refund_pending"} else (
        "no_action" if issue in {"valid_split_payment", "unsupported_claim"} else "action_required")

    entity_ids = lambda rows, key: list(dict.fromkeys(str(row[key]) for row in rows if row.get(key)))
    payment_refs = entity_ids(payments, "payment_reference")
    shipment_ids = [str(shipment["shipment_id"])] if shipment.get("shipment_id") else []
    items_ids = entity_ids(items, "item_id")
    sellers = entity_ids(items, "seller_id")
    ranked = [{"cause_code": issue.upper(), "rank": 1}]
    refund_lines = ([{"reason_code": reason_code, "amount_brl": refund_amount,
                      "entity_id": payment_refs[0] if payment_refs else oid}]
                    if refund_amount > 0 else [])
    total = round(sum(line["amount_brl"] for line in refund_lines), 2)
    output = {
        "schema_version": "day24-l3a-output-v2", "case_id": cid,
        "assessment": {"primary_issue": issue, "case_status": status_out, "confidence": confidence},
        "affected_entities": {"order_ids": [oid], "item_ids": items_ids[:20],
                              "seller_ids": sellers[:20], "payment_references": payment_refs[:20],
                              "shipment_ids": shipment_ids},
        "claim_assessments": [{"claim_id": "customer_complaint",
                               "verdict": "unsupported" if issue == "unsupported_claim" else
                                         "insufficient_evidence" if issue == "insufficient_evidence" else "supported",
                               "confidence": confidence, "evidence_refs": refs[:30]}],
        "root_cause_analysis": {"ranked_causes": ranked, "responsible_parties": responsible},
        "evidence_refs": refs[:30], "data_conflicts": conflicts,
        "financial_resolution": {"currency": "BRL", "recommended_refund_brl": total,
                                 "refund_lines": refund_lines},
        "resolution_actions": actions,
    }
    # Cheap verifier invariants before returning to CLI schema validation.
    if round(sum(row["amount_brl"] for row in refund_lines), 2) != total or not set(refs) <= consumed_refs:
        return investigate("VERIFIER_INVARIANT_FAILED")
    trace.emit(case_id=cid, event_type="verification_completed", actor="verifier",
               decision_code="PASS", evidence_refs=refs[:30])
    return output
