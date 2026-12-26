from prometheus_client import Counter

karvan_payments_processed_total = Counter(
    "karvan_payments_processed_total",
    "Payments processed",
    ["status", "failure_code"],
)
karvan_payment_amount_cents_total = Counter(
    "karvan_payment_amount_cents_total",
    "Total value of processed payments in cents",
    ["status"],
)
