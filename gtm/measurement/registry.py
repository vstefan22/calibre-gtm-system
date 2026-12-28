import json
from pathlib import Path

original = json.loads(Path(__file__).with_name("rules.json").read_text())
RULES = {r["id"]: r for r in original["metrics"]}
if len(RULES) != 58:
    raise ValueError("Invalid Calibre register")
VERSION = original["version"] + "-paid.1"
RULES["R5S"] = {**RULES["R5"], "id": "R5S", "metric": "Staffed response"}
RULES["R5"] = {
    **RULES["R5"],
    "metric": "Human response, 24/7",
    "definition": RULES["R5"]["definition"].replace("staffed", "elapsed"),
}
EXTRA = [
    (
        "P1",
        "Attempt to first client",
        "New outbound units signing a paid agreement / new outbound units attempted",
        500,
        "Inspect progression, timing and capacity by offer",
    ),
    (
        "P2",
        "Qualified to first client",
        "First paid signatures / qualified noncustomers",
        20,
        "Check outstanding approvals and buyer decisions",
    ),
    (
        "P3",
        "Paid offer rate",
        "Qualified noncustomers receiving paid terms / qualified noncustomers",
        20,
        "Inspect overdue proposals and evaluation requirements",
    ),
    (
        "P4",
        "Paid offer close",
        "First signatures matching written terms / noncustomers offered paid scope",
        20,
        "Review buyer reactions to price, scope and risk",
    ),
    (
        "P5",
        "First installment paid on time",
        "First installments fully satisfied by deadline / first installments due",
        10,
        "Check partial payments and disputes",
    ),
    (
        "P6",
        "Time to first signature",
        "Median days from acquisition to first paid signature",
        10,
        "Compare open ages with completed sales",
    ),
    (
        "P7",
        "First paid delivery",
        "First paid scopes accepted on time / first paid scopes due",
        10,
        "Review acceptance blockers",
    ),
    (
        "B1",
        "Discovery progression",
        "Units taking a meaningful buyer action / units holding discovery",
        20,
        "Check next steps and buyer evidence",
    ),
    (
        "B2",
        "Buyer commitments",
        "Buyer promises met by original deadline / buyer promises due",
        20,
        "Check seller dependencies before following up",
    ),
    (
        "B3",
        "Requested evidence",
        "Units fulfilling all due evidence requests on time / units with due requests",
        20,
        "Inspect missing documents and access",
    ),
]
for code, name, definition, n, check in EXTRA:
    RULES[code] = dict(
        id=code,
        metric=name,
        definition=definition,
        minimum_denominator=n,
        review="descriptive",
        basis="Calibre",
        diagnose=check,
        section="First paying client" if code.startswith("P") else "Buyer progress",
    )
WINDOWS = dict(
    F1=[30, 7, 14],
    F2=[45, 14, 30],
    F3=[14],
    F4=[30],
    F5=[90, 14, 30, 60],
    F6=[120, 30, 60, 90],
    F7=[210, 30, 60, 90, 120],
    R2=[60],
    R3=[30],
    R4=[30],
    R6=[14],
    R7=[60],
    Q1=[14],
    Q4=[21],
    Q5=[30],
    Q7=[30],
    Q8=[90],
    D1=[60],
    D2=[14],
    D3=[60],
    P1=[90, 30, 60, 120, 210],
    P2=[60, 14, 30, 90],
    P3=[30],
    P4=[60, 14, 30],
    B1=[14, 7, 30],
)
for key, rule in RULES.items():
    rule["windows"] = WINDOWS.get(key, [])
    rule["version"] = VERSION

GATES = {
    "fit": [
        "Current use",
        "Avoidable spend",
        "Recurring cost",
        "Critical workflows",
        "Notice date",
    ],
    "prebuilt": [
        "Workflow parity",
        "Migration",
        "Permissions",
        "Integrations",
        "Price tier",
    ],
    "adobe": ["Edition", "Integration dependencies", "Downtime", "Migration scope"],
    "drupal": ["Production version", "Site significance", "Migration scope", "Sponsor"],
    "rescue": [
        "Current failure",
        "Business impact",
        "Access rights",
        "Intervention scope",
    ],
    "other": ["Paid scope"],
}
COMMON = [
    "Buyer problem",
    "Economic case",
    "Delivery path",
    "Authority",
    "Decision trigger",
    "Agreed action",
]
MONEY = "signature installment payment refund credit cost delivery_cost recurring invoice".split()
DUE = "installment buyer_promise seller_promise evidence_request evaluation review decision wait launch scheduled nurture delivery_due next notice".split()
GLOBAL = "settings coverage incident recovered gmail audit_approval audit_rejection budget".split()
KINDS = (
    MONEY
    + DUE
    + GLOBAL
    + """assessment signature_void cancellation accepted_delivery
attempt contactable approved identified ready interest inquiry response buyer_action fulfilled
paid_offer terms_discussed blueprint_offer blueprint_delivery booked held no_show referral inbound partner
evaluation_start procurement approver technical commercial proof premise remit closed
message rejected deferred accepted bounce optout human_reply linkedin_start linkedin_reply dial
reactivation resolution review_result seed_inbox seed_spam auth_failure""".split()
)
TYPES = [
    "blueprint",
    "pilot",
    "implementation",
    "rescue",
    "migration",
    "consulting",
    "maintenance",
    "expansion",
]
IMPLEMENTATION = {"implementation", "rescue", "migration"}
PROGRESS = [
    "Invoice supplied",
    "Spend confirmed",
    "Requirements supplied",
    "Authority introduced",
    "Required NDA signed",
    "Migration sample",
    "Evaluation dataset",
    "Criteria agreed",
    "Terms requested",
    "Procurement started",
    "Review cleared",
    "Decision agreed",
    "Access provided",
]
DIMENSIONS = "offer campaign channel role experiment variant industry country size spend technology mailbox domain receiving_provider number local_hour opener attempt_number source".split()
