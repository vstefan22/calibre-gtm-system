from datetime import datetime
from decimal import Decimal
from django.db import transaction, connection
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from gtm.crm.models import Deal
from gtm.models import Company
from .models import Fact, Checkpoint
from .registry import KINDS, MONEY, GLOBAL, DUE, GATES, COMMON, PROGRESS, TYPES


def locked():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(64291357)")


def check(ok, message):
    if not ok:
        raise ValidationError(message)


class Input(serializers.Serializer):
    source = serializers.CharField(max_length=80, default="manual")
    external = serializers.CharField(max_length=240)
    company = serializers.PrimaryKeyRelatedField(
        queryset=Company.objects.all(), allow_null=True, default=None
    )
    deal = serializers.PrimaryKeyRelatedField(
        queryset=Deal.objects.all(), allow_null=True, default=None
    )
    kind = serializers.ChoiceField(choices=KINDS)
    occurred = serializers.DateTimeField()
    due = serializers.DateTimeField(allow_null=True, default=None)
    amount = serializers.DecimalField(
        max_digits=18,
        decimal_places=2,
        min_value=Decimal(0),
        allow_null=True,
        default=None,
    )
    reference = serializers.CharField(max_length=240, allow_blank=True, default="")
    evidence = serializers.CharField(max_length=4000)
    offer = serializers.ChoiceField(choices=list(GATES), allow_blank=True, default="")
    data = serializers.DictField(default=dict)
    reason = serializers.CharField(allow_blank=True, default="")
    revision = serializers.IntegerField(default=1, min_value=1)


def number(value, low=0, high=10**12):
    return type(value) in (float, int) and low <= value <= high


def validate_data(kind, d):
    for key in (
        "ask",
        "objection",
        "line_type",
        "number",
        "person",
        "channel",
        "parent",
        "type",
        "owner",
        "action",
        "reason",
        "outcome",
        "mailbox",
        "destination",
        "sequence",
        "offer_ref",
    ):
        check(key not in d or isinstance(d[key], str), f"Expected text for {key}")
    if kind == "settings":
        for key in [
            "annual",
            "pace",
            "allowance",
            "profit_plan",
            "loaded_rate",
            "client_goal",
            "budget",
            "target_due",
            "hours_budget",
        ]:
            check(key not in d or number(d[key]), f"Invalid {key}")
        check(
            number(d.get("implementation_win", 0), 0, 1),
            "Expected a fraction for implementation win probability",
        )
        check(d.get("mode", "auto") in ("auto", "first", "growth"), "Unknown objective")
        check(
            all(type(d.get(k, 0)) is int for k in ("start_hour", "end_hour")),
            "Use whole staffed hours",
        )
        check(
            0 <= d.get("start_hour", 9) < d.get("end_hour", 17) <= 24,
            "Check staffed hours",
        )
        check(
            number(d.get("goal_probability", 0.9), 0.001, 0.9999),
            "Choose probability between 0 and 1",
        )
        check(isinstance(d.get("scenarios", {}), dict), "Provide a scenario map")
        for name, scenario in d.get("scenarios", {}).items():
            check(
                name in ["base", "conservative", "optimistic"]
                and isinstance(scenario, dict),
                "Invalid scenario",
            )
            check(
                number(scenario.get("cycle"), 1, 365)
                and type(scenario["cycle"]) is int,
                "Provide cycle in working days",
            )
            for k in ["p", "win"]:
                check(
                    number(scenario.get(k), 0, 1),
                    "Provide future and qualified probabilities from 0 through 1",
                )
            check(
                isinstance(scenario.get("segments", []), list)
                and isinstance(scenario.get("changes", []), list),
                "Expected lists of segments and changes",
            )
            check(
                isinstance(scenario.get("units", {}), dict),
                "Provide company probabilities",
            )
            for match in scenario.get("segments", []):
                check(
                    isinstance(match, dict)
                    and number(match.get("p"), 0, 1)
                    and number(match.get("min_days", 0))
                    and number(match.get("max_age", 3650)),
                    "Invalid segment",
                )
            for key, p in scenario.get("units", {}).items():
                check(number(p, 0, 1), "Invalid unit probability")
            for fix in scenario.get("changes", []):
                check(
                    all(
                        number(fix.get(k))
                        for k in ["units", "fee", "cost", "hours", "delay"]
                    )
                    and number(fix.get("p"), 0, 1)
                    and type(fix["units"]) is int
                    and fix.get("name"),
                    "Incomplete improvement",
                )
    if kind == "buyer_action":
        check(d.get("action") in PROGRESS, "Specify a meaningful buyer action")
    if kind == "gmail":
        check(number(d.get("rate"), 0, 100), "Supply reported percentage points")
    if kind in [
        "audit_approval",
        "audit_rejection",
        "premise",
        "remit",
        "technical",
        "commercial",
        "proof",
        "review_result",
    ]:
        check(
            d.get("result") in ("pass", "fail", "unknown"),
            "Specify pass, fail or unknown",
        )
    if kind == "closed":
        check(
            d.get("outcome")
            in [
                "competitor",
                "incumbent",
                "internal",
                "no decision",
                "indefinite",
                "silence",
                "disqualified",
                "won",
            ],
            "Supply a commercial outcome",
        )
        check(
            d.get("outcome") != "silence" or d.get("reason", "unknown") == "unknown",
            "Silence cannot establish a cause",
        )
    if kind == "assessment":
        check(isinstance(d.get("gates"), dict), "Supply the assessment")
        check(
            all(v in ("pass", "fail", "unknown") for v in d["gates"].values()),
            "Invalid gate",
        )
    if kind == "signature":
        check(
            d.get("type") in TYPES and d.get("binding") is True,
            "Confirm a signed, binding paid scope",
        )
    if kind == "recurring":
        check(
            d.get("type")
            in ("base", "expansion", "downgrade", "cancel", "reactivation"),
            "Specify recurring movement",
        )
    if kind == "dial":
        check(
            not d.get("substantive") or d.get("target") is True,
            "Confirm target connection",
        )
    for key in [
        "spend",
        "recurring",
        "fee",
        "extras",
        "months",
        "hours",
        "value",
        "remaining_days",
        "used",
        "limit",
    ]:
        check(key not in d or number(d[key]), f"Check {key}")
    for key in [
        "target",
        "substantive",
        "live_booking",
        "technical",
        "bad",
        "requires_evaluation",
        "automated",
        "complete",
        "final",
        "fit",
        "verified",
    ]:
        check(key not in d or type(d[key]) is bool, f"Invalid {key} flag")
    for key in ["planned_end", "decision_date", "covered_from", "through"]:
        if key in d:
            dt = datetime.fromisoformat(d[key])
            check(timezone.is_aware(dt), f"Provide offset for {key}")


def qualification(offer, d):
    check(offer in GATES, "Choose a current offer")
    requirements = COMMON + GATES[offer]
    missing = [k for k in requirements if d["gates"].get(k) != "pass"]
    result = {"missing": missing, "passed": not missing}
    if offer == "fit":
        s, r = d.get("spend"), d.get("recurring")
        if s is None or r is None or s < 36000 or r > s * 0.5:
            missing.append("Standard replacement economics")
        if all(k in d for k in ("spend", "recurring", "fee", "months", "extras")):
            cost = d["fee"] + d["extras"]
            result.update(
                savings=round(max(0, 36 - d["months"]) * (s - r) / 12 - cost, 2),
                break_even=round(d["months"] + 12 * cost / (s - r), 1)
                if s > r
                else None,
            )
    result["passed"] = not missing
    return result


def financial(row):
    k, d, ref, value = row.kind, row.data, row.reference, row.amount
    check(ref, "Supply a unique document or transaction reference")
    active = Fact.objects.filter(replacement=None).exclude(pk=row.replaces_id)
    if k in MONEY:
        check(value and value > 0, "Supply a positive amount")
        if d.get("currency", "USD") == "USD":
            check(d.get("usd_rate", 1) == 1, "USD requires a one-to-one rate")
        if d.get("currency", "USD") != "USD":
            check(
                number(d.get("usd_rate"), 0.000001) and d.get("rate_source"),
                "Supply exchange rate and source",
            )
    if k in [
        "payment",
        "refund",
        "credit",
        "installment",
        "invoice",
        "cancellation",
        "accepted_delivery",
        "delivery_due",
        "signature_void",
    ]:
        field = {
            "payment": "installment",
            "refund": "payment",
            "credit": "signature",
        }.get(k, "signature")
        parent = active.filter(
            company=row.company,
            kind=field,
            reference=d.get("parent"),
            occurred__lte=row.occurred,
        ).first()
        check(parent, f"Select an earlier {field} reference for this company")
        if k in ("payment", "refund", "credit", "installment"):
            check(
                d.get("currency", "USD") == parent.data.get("currency", "USD"),
                "Use matching currencies",
            )
            total = sum(
                x.amount
                for x in active.filter(
                    company=row.company, kind=k, data__parent=parent.reference
                )
            )
            check(
                total + value <= parent.amount, "Allocations exceed the source amount"
            )
        if k == "credit":
            prepaid = active.filter(
                company=row.company,
                kind="signature",
                reference=d.get("prepaid"),
                occurred__lte=row.occurred,
                data__type="blueprint",
            ).first()
            check(
                prepaid
                and prepaid != parent
                and prepaid.data.get("currency", "USD") == d.get("currency", "USD"),
                "Choose a distinct prior Blueprint",
            )
            check(
                value
                + sum(
                    x.amount
                    for x in active.filter(kind=k, data__prepaid=prepaid.reference)
                )
                <= prepaid.amount,
                "Blueprint already credited",
            )


@transaction.atomic
def ingest(rows, actor, at, preview=False):
    locked()
    check(isinstance(rows, list) and 0 < len(rows) <= 500, "Provide 1–500 records")
    results = []
    for raw in rows:
        check(isinstance(raw, dict), "Expected a record")
        form = Input(data=raw)
        form.is_valid(raise_exception=True)
        values = dict(form.validated_data)
        k = values["kind"]
        revision = values["revision"]
        history = Fact.objects.filter(
            source=values["source"], external=values["external"]
        )
        old = history.filter(revision=revision).first()
        if old:
            if k == "assessment":
                values["data"]["assessment"] = qualification(
                    values["offer"], values["data"]
                )
            check(
                all(getattr(old, key) == value for key, value in values.items()),
                "Source ID already exists with different content",
            )
            results.append({"id": str(old.pk), "replay": True})
            continue
        previous = history.order_by("-revision").first()
        check(
            revision == (previous.revision + 1 if previous else 1), "Revision conflict"
        )
        row = Fact(actor=actor, replaces=previous, **values)
        if previous:
            check(
                row.reason
                and (
                    previous.kind,
                    previous.company_id,
                    previous.reference,
                    previous.deal_id,
                )
                == (k, row.company_id, row.reference, row.deal_id),
                "Correction requires reason and original identity",
            )
            if k in MONEY:
                check(
                    not Fact.objects.filter(
                        replacement=None, data__parent=row.reference
                    ).exists(),
                    "Correct child allocations first",
                )
        if row.source == "audit":
            check(k in ("audit_approval", "audit_rejection"), "Invalid audit type")
        check(k in GLOBAL or row.company_id, "Select a verified company")
        check(
            not row.deal or row.deal.company_id == row.company_id,
            "Opportunity belongs to a different company",
        )
        check(row.occurred <= at, "Occurrence cannot be in the future")
        check(k not in DUE or row.due, "A deadline is required")
        if k == "coverage" and row.data.get("complete"):
            check(row.due and row.due >= row.occurred, "Supply a coverage expiry")
        check(
            k
            not in DUE
            + [
                "inquiry",
                "paid_offer",
                "message",
                "response",
                "fulfilled",
                "resolution",
                "incident",
                "recovered",
                "coverage",
            ]
            or row.reference,
            "Enter a reference",
        )
        d = row.data
        validate_data(k, d)
        if k == "settings":
            previous_settings = {}
            for saved in Fact.objects.filter(
                kind="settings", replacement=None
            ).order_by("occurred", "created_at"):
                previous_settings.update(saved.data)
            validate_data(k, {**previous_settings, **d})
        if k in MONEY + [
            "signature_void",
            "cancellation",
            "accepted_delivery",
            "delivery_due",
        ]:
            financial(row)
        if k == "assessment":
            check(row.deal and row.offer in GATES, "Choose an opportunity and offer")
            expected = (
                row.deal.campaign_ref.built_in_offer if row.deal.campaign_ref else None
            )
            check(not expected or expected == row.offer, "Use the assigned offer")
            d["assessment"] = qualification(row.offer, d)
            deal = Deal.objects.select_for_update().get(pk=row.deal_id)
            if deal.stage not in ("Closed Won", "Closed Lost"):
                if d["assessment"]["passed"]:
                    deal.qualified_date = deal.qualified_date or timezone.localdate(
                        row.occurred
                    )
                    if deal.stage in ("Discovery", "", "Qualified"):
                        deal.stage = "Qualified"
                elif deal.stage == "Qualified":
                    deal.stage = "Discovery"
                deal.save(update_fields=["stage", "qualified_date"])
        if k == "response":
            check(
                d.get("human") is True and not d.get("automated"),
                "Confirm a relevant human answer",
            )
        row.save()
        results.append({"id": str(row.pk), "assessment": d.get("assessment")})
    Checkpoint.objects.update_or_create(name="worker", defaults={"dirty": True})
    if preview:
        transaction.set_rollback(True)
    return results
