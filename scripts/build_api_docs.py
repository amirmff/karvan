#!/usr/bin/env python3
"""Build Karvan's API reference from the OpenAPI documents captured from the services."""

from __future__ import annotations

import html
import json
from pathlib import Path

from pdf_utils import ROOT, SRC, build_pdf, cover_html, raw_body

OPENAPI = ROOT / "docs" / "openapi"
PDF = ROOT / "docs" / "pdf" / "Karvan_API_Documentation.pdf"

SERVICES = [
    {
        "key": "user",
        "title": "User Service",
        "short": "user",
        "port": 8001,
        "db": "PostgreSQL · `karvan_users`",
        "prefix": "`/api/auth`, `/api/users`",
        "intro": (
            "Owns accounts and the only copy of password hashes. Registration hashes the password "
            "with Argon2id; login issues an HS256 access token (30 minutes) and refresh token "
            "(7 days). All other services verify those tokens locally with the shared signing key, "
            "so an authenticated request does not cause a call back to this service."
        ),
        "colors": "teal",
    },
    {
        "key": "product",
        "title": "Product Service",
        "short": "product",
        "port": 8002,
        "db": "MongoDB · `karvan_products`",
        "prefix": "`/api/products`, `/api/categories`",
        "intro": (
            "The catalog lives in MongoDB because product documents are read far more often than "
            "they are written and carry flexible tags. Reads are public. Writes require an admin "
            "token and enforce unique SKUs and slugs. Search is a case-insensitive substring match "
            "over name, description, tags and category; the seed catalog contains 16 products."
        ),
        "colors": "amber",
    },
    {
        "key": "order",
        "title": "Order Service",
        "short": "order",
        "port": 8003,
        "db": "PostgreSQL · `karvan_orders`",
        "prefix": "`/api/orders`",
        "intro": (
            "Coordinates checkout. It reads product prices and stock from the Product Service, "
            "charges the Payment Service, and stores the order, its status history and an outbox "
            "row in one database. A background publisher drains the outbox to RabbitMQ. Prices and "
            "product names are copied into order items so later catalog edits do not rewrite history."
        ),
        "colors": "teal",
    },
    {
        "key": "payment",
        "title": "Payment Service",
        "short": "payment",
        "port": 8004,
        "db": "PostgreSQL · `karvan_payments`",
        "prefix": "`/api/payments`",
        "intro": (
            "A deliberately simulated card processor. It stores one payment per idempotency key "
            "and lets callers choose an outcome with a test token. A business decline is a stored "
            "`failed` payment returned with HTTP 201; a simulated outage returns HTTP 503 and "
            "stores nothing. Replaying a key with the same request returns the original payment "
            "with HTTP 200."
        ),
        "colors": "amber",
    },
    {
        "key": "notification",
        "title": "Notification Service",
        "short": "notification",
        "port": 8005,
        "db": "PostgreSQL · `karvan_notifications`",
        "prefix": "`/api/notifications`",
        "intro": (
            "Consumes `order.paid` and `order.payment_failed` events from RabbitMQ, renders a plain "
            "text and HTML email, sends it over SMTP to Mailpit, and keeps one notification record "
            "per `event_id`. Duplicate deliveries are acknowledged without sending again. Three "
            "failed SMTP attempts move the message to the dead-letter queue."
        ),
        "colors": "teal",
    },
]

SECTION_OF_TAG = {
    "user": {"auth", "users"},
    "product": {"catalog"},
    "order": {"orders"},
    "payment": {"payments"},
    "notification": {"notifications"},
}
ROLE_OVERRIDES = {
    ("user", "GET", "/users"): "Admin",
    ("user", "GET", "/users/{user_id}"): "Admin",
    ("product", "POST", "/products"): "Admin",
    ("product", "PATCH", "/products/{product_id}"): "Admin",
    ("product", "DELETE", "/products/{product_id}"): "Admin",
    ("order", "PATCH", "/orders/{order_id}/status"): "Admin",
    ("order", "GET", "/orders"): "Signed-in; `all=true` is admin-only",
    ("order", "GET", "/orders/{order_id}"): "Owner or admin",
    ("payment", "POST", "/payments"): "Signed-in",
    ("payment", "GET", "/payments"): "Own payments; admin sees all",
    ("payment", "GET", "/payments/{payment_id}"): "Owner or admin",
    ("notification", "GET", "/notifications"): "Own notifications; admin sees all",
    ("notification", "GET", "/notifications/{notification_id}"): "Owner or admin",
}

DESCRIPTIONS = {
    ("user", "POST", "/auth/register"): "Creates a customer account, hashes the password with Argon2id and returns an access/refresh token pair with the new profile.",
    ("user", "POST", "/auth/login"): "Verifies credentials and issues a fresh token pair. Unknown email and wrong password return the same 401 response.",
    ("user", "POST", "/auth/refresh"): "Exchanges a valid refresh token for a new access/refresh pair. Access tokens are rejected here.",
    ("user", "GET", "/users/me"): "Returns the signed-in user's profile.",
    ("user", "PATCH", "/users/me"): "Updates editable profile fields. Email and role cannot be changed; an empty body returns 422.",
    ("user", "POST", "/users/me/password"): "Changes the password after checking the current one. Returns 204 on success.",
    ("user", "GET", "/users"): "Admin-only paginated list of accounts, newest first.",
    ("user", "GET", "/users/{user_id}"): "Admin-only lookup of one account.",
    ("product", "GET", "/products"): "Public catalog search with a case-insensitive substring match over name, description, tags and category, plus filters, sorting and pagination.",
    ("product", "POST", "/products"): "Adds a product. Requires an admin token; SKU and explicit slug must be unique. An omitted slug is generated from the name.",
    ("product", "GET", "/products/{id_or_slug}"): "Fetches one product by its `prd_…` id or its URL slug.",
    ("product", "GET", "/categories"): "Lists categories with the number of products in each, sorted by name.",
    ("product", "PATCH", "/products/{product_id}"): "Partially updates a product. At least one editable field is required; unknown or empty payloads return 422.",
    ("product", "DELETE", "/products/{product_id}"): "Deletes a product. Historical orders keep their own item snapshots and are unaffected.",
    ("order", "POST", "/orders"): "Prices the cart from the Product Service, applies the shipping rule, stores the order and charges the Payment Service with retries. A declined or unavailable payment still returns 201, with order status `PAYMENT_FAILED`.",
    ("order", "GET", "/orders"): "Lists the caller's orders, newest first. Admins can pass `all=true` to see every customer's orders. Filter by `status`.",
    ("order", "GET", "/orders/{order_id}"): "Returns an order with item snapshots, payment summary and status history. Only the owner or an admin may read it.",
    ("order", "PATCH", "/orders/{order_id}/status"): "Admin-only fulfilment transition: `PAYMENT_FAILED → CANCELLED`, `PAID → SHIPPED`, or `SHIPPED → DELIVERED`. Records a timestamped event; other transitions return 409.",
    ("payment", "POST", "/payments"): "Processes a simulated payment. Requires `Idempotency-Key`; replaying the same key with the same request returns the stored payment. `tok_error` simulates a processor outage and stores nothing.",
    ("payment", "GET", "/payments"): "Lists payments visible to the caller, newest first: own payments for customers, all for admins. Filter by `order_id` or `status`.",
    ("payment", "GET", "/payments/{payment_id}"): "Returns one payment to its owner or an administrator.",
    ("notification", "GET", "/notifications"): "Lists notification records; signed-in users see their own, admins see all. Filter by `order_id` or `status`.",
    ("notification", "GET", "/notifications/{notification_id}"): "Returns one notification record to its owner or an administrator.",
}

NOTES = {
    ("order", "POST", "/orders"): "A 201 response means the order resource exists. Check `status` (`PAID` or `PAYMENT_FAILED`) and `payment.failure_code` to decide what happened. `503` is returned before an order is created if the catalog cannot be reached.",
    ("order", "GET", "/orders"): "`all=true` with a customer token returns 403. Status values: `PAYMENT_PENDING`, `PAYMENT_FAILED`, `PAID`, `SHIPPED`, `DELIVERED`, `CANCELLED`.",
    ("payment", "POST", "/payments"): "Responses: 201 for a new stored payment (success or decline), 200 for an idempotent replay, 409 when the key was used for a different request, 503 for `tok_error`. The raw payment token is never stored or returned.",
    ("user", "POST", "/auth/register"): "Duplicate email (case-insensitive) returns 409. Passwords must be 8–128 characters.",
    ("user", "PATCH", "/users/me"): "Only `full_name`, `phone`, `address_line`, `city`, `postal_code` and `country` are accepted. Unknown fields return 422.",
}

STATUS_TEXT = {
    "200": "OK",
    "201": "Created",
    "204": "No content",
    "400": "Bad request",
    "401": "Unauthenticated",
    "403": "Forbidden",
    "404": "Not found",
    "409": "Conflict",
    "422": "Validation error",
    "503": "Dependency unavailable",
}

FIELD_EXAMPLES = {
    "email": "maya@example.com",
    "password": "correct-horse-9",
    "current_password": "correct-horse-9",
    "new_password": "a-longer-password-7",
    "full_name": "Maya Buyer",
    "phone": "+98 912 000 0000",
    "address_line": "12 Niloofar Street",
    "city": "Tehran",
    "postal_code": "1234567890",
    "country": "IR",
    "role": "customer",
    "sku": "KAR-DESK-21",
    "name": "Linen Desk Mat",
    "slug": "linen-desk-mat",
    "description": "A wide linen mat for a tidy desk.",
    "category": "Desk",
    "tags": ["desk", "linen"],
    "image_url": None,
    "price_cents": 3900,
    "stock": 40,
    "currency": "USD",
    "quantity": 1,
    "product_id": "prd_linen_mat",
    "payment_token": "tok_success",
    "order_id": "ord_5a05106c1ff445f0b87243b0",
    "amount_cents": 9299,
    "note": "Handed to the courier",
    "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9…",
}


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def ref_name(schema: dict) -> str | None:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    return None


def resolve(spec: dict, schema: dict) -> tuple[dict, str | None]:
    name = ref_name(schema)
    if name is None:
        return schema, None
    return spec["components"]["schemas"].get(name, {}), name


def non_null_branch(schema: dict) -> dict:
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [item for item in schema[key] if item.get("type") != "null"]
            if options:
                merged = dict(options[0])
                if "description" in schema:
                    merged["description"] = schema["description"]
                if "default" in schema:
                    merged.setdefault("default", schema["default"])
                return merged
    return schema


def type_label(spec: dict, schema: dict) -> str:
    if not schema:
        return "any"
    if "$ref" in schema:
        return ref_name(schema) or "object"
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [type_label(spec, item) for item in schema[key]]
            nullable = "null" in options
            real = []
            for option in options:
                if option != "null" and option not in real:
                    real.append(option)
            text = " | ".join(real) if real else "null"
            return f"{text} (nullable)" if nullable else text
    if "const" in schema:
        return f"`{json.dumps(schema['const'])}`"
    kind = schema.get("type")
    if kind == "array":
        return f"{type_label(spec, schema.get('items', {}))}[]"
    if kind == "object":
        return "object"
    if kind == "string":
        return {"date-time": "date-time", "email": "email", "uri": "uri"}.get(schema.get("format", ""), "string")
    return kind or "any"


def constraints_text(spec: dict, schema: dict) -> str:
    base = schema
    target = non_null_branch(schema)
    if "$ref" in target:
        target, _ = resolve(spec, target)
    bits: list[str] = []
    if "enum" in target:
        bits.append("one of " + ", ".join(f"`{esc(v)}`" for v in target["enum"]))
    if "const" in target:
        bits.append(f"must be `{esc(json.dumps(target['const']))}`")
    if target.get("minLength") is not None or target.get("maxLength") is not None:
        low, high = target.get("minLength"), target.get("maxLength")
        if low is not None and high is not None:
            bits.append(f"{low}–{high} characters")
        elif low is not None:
            bits.append(f"at least {low} characters")
        elif high is not None:
            bits.append(f"at most {high} characters")
    if target.get("minItems") is not None or target.get("maxItems") is not None:
        low, high = target.get("minItems"), target.get("maxItems")
        if low is not None and high is not None:
            bits.append(f"{low}–{high} items")
        elif low is not None:
            bits.append(f"at least {low} items")
        else:
            bits.append(f"at most {high} items")
    if target.get("minimum") is not None or target.get("maximum") is not None:
        low, high = target.get("minimum"), target.get("maximum")
        if low is not None and high is not None:
            bits.append(f"{low}–{high} inclusive")
        elif low is not None:
            bits.append(f"≥ {low}")
        else:
            bits.append(f"≤ {high}")
    if target.get("pattern"):
        bits.append(f"pattern `{esc(target['pattern'])}`")
    if target.get("format") and target["format"] not in ("date-time", "email", "uri"):
        bits.append(f"format `{esc(target['format'])}`")
    if "default" in base and base["default"] is not None:
        bits.append(f"default `{esc(base['default'])}`")
    description = base.get("description") or target.get("description") or ""
    pieces = []
    if description:
        pieces.append(esc(description))
    if bits:
        pieces.append("; ".join(bits))
    return " · ".join(pieces)


def access_label(service: str, method: str, path: str, op: dict) -> str:
    override = ROLE_OVERRIDES.get((service, method, path))
    if override:
        return override
    return "Public" if not op.get("security") else "Signed-in user"


def is_public(op: dict) -> bool:
    return not op.get("security")


def operation_path(service: str, path: str) -> str:
    return f"/api{path}"


def field_table(spec: dict, schema: dict) -> str:
    target, _ = resolve(spec, schema)
    props = target.get("properties", {})
    required = set(target.get("required", []))
    if not props:
        return '<p class="small muted">No fields.</p>'
    rows = []
    for name, prop in props.items():
        label = esc(name)
        notes = constraints_text(spec, prop) or "—"
        rows.append(
            f"<tr><td><code>{label}</code></td><td>{esc(type_label(spec, prop))}</td>"
            f"<td>{'yes' if name in required else 'no'}</td><td>{notes}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Field</th><th>Type</th><th>Required</th><th>Notes</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def param_table(spec: dict, op: dict) -> str:
    params = op.get("parameters", [])
    if not params:
        return ""
    rows = []
    for param in params:
        schema = param.get("schema", {})
        notes = constraints_text(spec, schema) or esc(param.get("description", "") or "—")
        if "default" in schema and "default" not in notes:
            notes = (notes + " · " if notes and notes != "—" else "") + f"default `{esc(schema['default'])}`"
        rows.append(
            f"<tr><td><code>{esc(param['name'])}</code></td><td>{esc(param['in'])}</td>"
            f"<td>{esc(type_label(spec, schema))}</td><td>{'yes' if param.get('required') else 'no'}</td>"
            f"<td>{notes}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Name</th><th>In</th><th>Type</th><th>Required</th><th>Notes</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def example_for(spec: dict, schema: dict, *, depth: int = 0) -> object:
    schema = non_null_branch(schema)
    if "$ref" in schema:
        resolved = spec["components"]["schemas"].get(ref_name(schema) or "", {})
        return example_for(spec, resolved, depth=depth + 1 if depth < 8 else depth)
    if "example" in schema:
        return schema["example"]
    if "default" in schema and schema["default"] is not None:
        return schema["default"]
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        result = {}
        for name, prop in schema.get("properties", {}).items():
            result[name] = example_for(spec, prop, depth=depth + 1)
        return result
    if kind == "array":
        return [example_for(spec, schema.get("items", {}), depth=depth + 1)]
    if kind == "integer":
        return 1
    if kind == "number":
        return 1.0
    if kind == "boolean":
        return True
    if kind == "string":
        return "string"
    return None


def example_request(spec: dict, schema: dict) -> object:
    if "$ref" in schema:
        name = ref_name(schema) or ""
        resolved = spec["components"]["schemas"].get(name, {})
        result = {}
        for prop_name, prop in resolved.get("properties", {}).items():
            if prop_name in FIELD_EXAMPLES:
                if prop_name == "payment_token":
                    result[prop_name] = "tok_success"
                elif prop_name == "image_url":
                    continue
                else:
                    result[prop_name] = FIELD_EXAMPLES[prop_name]
            else:
                result[prop_name] = example_for(spec, prop)
        return result
    return example_for(spec, schema)


def render_endpoint(spec: dict, service: str, path: str, method: str, op: dict) -> str:
    method_upper = method.upper()
    key = (service, method_upper, path)
    desc = DESCRIPTIONS.get(key, op.get("description") or op.get("summary") or "")
    role = access_label(service, method_upper, path, op)
    pills = []
    if is_public(op):
        pills.append('<span class="pill public">Public</span>')
    else:
        pills.append('<span class="pill">Bearer JWT</span>')
    if role not in ("Public", "Signed-in user") and not role.startswith("Signed-in"):
        pills.append(f'<span class="pill role">{esc(role)}</span>')
    elif role.startswith("Signed-in"):
        pills.append(f'<span class="pill role">{esc(role)}</span>')

    parts = [
        '<article class="endpoint">',
        f'<div class="endpoint-head"><span class="method {method}">{method_upper}</span>'
        f'<span class="path">{esc(operation_path(service, path))}</span>'
        f'<span class="op-id">{esc(op.get("operationId", ""))}</span></div>',
        f'<p class="endpoint-desc">{esc(desc)}</p>',
        f'<div class="api-meta">{"".join(pills)}<span class="pill">direct: <code>{esc(path)}</code></span></div>',
    ]
    params = param_table(spec, op)
    if params:
        parts.append("<h4>Parameters</h4>" + params)

    request_body = op.get("requestBody", {})
    if request_body:
        content = request_body.get("content", {}).get("application/json", {})
        schema = content.get("schema", {})
        schema_name = ref_name(schema)
        target, _ = resolve(spec, schema)
        parts.append(f"<h4>Request body — <span class='mono'>{esc(schema_name or 'JSON')}</span></h4>")
        parts.append(field_table(spec, schema))
        example = example_request(spec, schema)
        parts.append(
            '<p class="small muted" style="margin-bottom:1.2mm">Example request body (illustrative values)</p>'
            f'<pre><code>{esc(json.dumps(example, indent=2))}</code></pre>'
        )

    responses = op.get("responses", {})
    rows = []
    for code in sorted(responses, key=lambda value: (int(value) if value.isdigit() else 999, value)):
        response = responses[code]
        content = response.get("content", {}).get("application/json", {})
        schema = content.get("schema", {})
        if schema:
            response_schema = type_label(spec, schema)
        else:
            response_schema = "—"
        rows.append(
            f'<div class="response-row"><span class="code">{esc(code)}</span>'
            f'<span>{esc(STATUS_TEXT.get(code, response.get("description") or ""))}</span>'
            f'<span class="schema">{esc(response_schema)}</span></div>'
        )
    parts.append("<h4>Responses</h4><div class=\"response-list\">" + "".join(rows) + "</div>")
    note = NOTES.get(key)
    if note:
        parts.append(f'<div class="note">{esc(note)}</div>')
    parts.append("</article>")
    return "\n".join(parts)


def endpoint_index_rows(all_ops: list[tuple[str, str, str, dict]]) -> str:
    rows = []
    for service, path, method, op in all_ops:
        key = (service, method.upper(), path)
        role = access_label(service, method.upper(), path, op)
        rows.append(
            f"<tr><td>{esc(next(item['title'] for item in SERVICES if item['key'] == service))}</td>"
            f'<td><span class="method {method}" style="font-size:7pt;min-width:12mm;padding:0.7mm 1.6mm">{method.upper()}</span></td>'
            f"<td><code>{esc(operation_path(service, path))}</code></td>"
            f"<td>{esc(op.get('summary',''))}</td><td>{esc(role)}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Service</th><th>Method</th><th>Gateway path</th><th>Operation</th><th>Access</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def schema_appendix(specs: dict[str, dict]) -> str:
    skip = {"HTTPValidationError", "ValidationError"}
    out = []
    for service in SERVICES:
        spec = specs[service["key"]]
        names = [name for name in spec.get("components", {}).get("schemas", {}) if name not in skip]
        if not names:
            continue
        out.append(f"<h3>{service['title']}</h3>")
        for name in names:
            schema = spec["components"]["schemas"][name]
            description = schema.get("description")
            heading = f'<h4><span class="mono">{esc(name)}</span></h4>'
            if description:
                heading += f'<p class="small muted">{esc(description)}</p>'
            fields = field_table(spec, schema)
            out.append(f'<div class="schema-block">{heading}{fields}</div>')
    return "\n".join(out)


def main() -> None:
    specs = {
        service["key"]: json.loads((OPENAPI / f"{service['key']}.json").read_text(encoding="utf-8"))
        for service in SERVICES
    }
    all_ops: list[tuple[str, str, str, dict]] = []
    for service in SERVICES:
        spec = specs[service["key"]]
        for path, operations in spec["paths"].items():
            for method, op in operations.items():
                if method.lower() not in ("get", "post", "patch", "put", "delete"):
                    continue
                if path in ("/health", "/ready") or set(op.get("tags", [])) & {"operations", "health"}:
                    continue
                all_ops.append((service["key"], path, method, op))

    sections = []
    sections.append(
        """
<div class="doc-head">
  <div class="eyebrow">Karvan · API reference</div>
  <h1>Karvan service APIs</h1>
  <p class="lede">Endpoints, payloads and authentication for the five services behind the Karvan storefront. All public routes are reached through one gateway; each service keeps its own database and contract.</p>
  <div class="doc-meta">
    <div>Version<b>1.0.0</b></div>
    <div>Interface<b>REST / JSON over HTTP</b></div>
    <div>Source<b>OpenAPI captured from the running services</b></div>
<div>Operations documented<b>__OP_COUNT__ business endpoints</b></div>
  </div>
</div>

<h2>1. Reading this reference</h2>
<p>Every business route is shown at the gateway, with an <code>/api</code> prefix. The gateway strips that prefix and forwards the request to the owning service. For example, <code>POST /api/orders</code> becomes <code>POST /orders</code> on the Order Service. Health and metrics endpoints are not routed through the gateway and are listed separately below.</p>
<p>In local Docker Compose the gateway answers on <code>http://localhost:8080</code>. In Kubernetes the ingress controller matches the host <code>karvan.local</code> and forwards to the same gateway, so requests need that Host header (or a hosts-file entry) when using a port-forward.</p>
"""
    )
    sections[0] = sections[0].replace("__OP_COUNT__", str(len(all_ops)))
    base_rows = "\n".join(
        f"<tr><td><b>{esc(service['title'])}</b></td><td>{service['prefix']}</td>"
        f"<td><code>http://localhost:{service['port']}</code></td><td>{service['db']}</td>"
        f"<td><code>/docs</code> on the service port</td></tr>"
        for service in SERVICES
    )
    sections.append(
        "<table><thead><tr><th>Service</th><th>Gateway prefix</th><th>Direct address (local)</th><th>Owns</th><th>Swagger UI</th></tr></thead>"
        f"<tbody>{base_rows}</tbody></table>"
    )
    sections.append(
        """
<p>Each service also exposes <code>GET /health</code> (liveness), <code>GET /ready</code> (readiness, including its database; the Notification Service also checks its RabbitMQ consumer) and <code>GET /metrics</code> in Prometheus text format. These operational endpoints are scraped directly and are not part of the public gateway contract.</p>
<div class="legend">
  <span><i style="background:#1e6b66"></i>GET</span>
  <span><i style="background:#b36a22"></i>POST</span>
  <span><i style="background:#3b6a86"></i>PATCH</span>
  <span><i style="background:#a84c35"></i>DELETE</span>
  <span><span class="pill public">Public</span> no token required</span>
  <span><span class="pill">Bearer JWT</span> access token from the User Service</span>
</div>
<div class="note"><b>Where the contracts live.</b> The machine-readable OpenAPI 3.1 documents are saved in <code>docs/openapi/</code> (one file per service). They were captured from the running stack and are the source for this reference. The live services also serve them at <code>/openapi.json</code> and render Swagger UI at <code>/docs</code>.</div>

<h2 class="chapter">2. Authentication and roles</h2>
<p>The User Service is the only issuer of tokens. It signs HS256 JWTs with a shared secret and the issuer <code>karvan-user-service</code>; the other four services verify the signature locally. This keeps authentication off the synchronous request path while avoiding a per-request call to the User Service.</p>
<table>
<thead><tr><th>Token</th><th>Lifetime</th><th>Claim <code>type</code></th><th>Use</th></tr></thead>
<tbody>
<tr><td>Access token</td><td>30 minutes</td><td><code>access</code></td><td><code>Authorization: Bearer &lt;token&gt;</code> on protected routes</td></tr>
<tr><td>Refresh token</td><td>7 days</td><td><code>refresh</code></td><td>POST body to <code>/api/auth/refresh</code>; rejected as a bearer token</td></tr>
</tbody></table>
<p>Both tokens carry <code>sub</code> (user id), <code>email</code>, <code>role</code>, <code>iss</code>, <code>aud</code>, <code>iat</code>, <code>exp</code>, <code>type</code> and a unique <code>jti</code>. A request with a missing, malformed, expired or wrong-purpose token gets <code>401</code>; a valid token whose role is not allowed gets <code>403</code>.</p>
<table>
<thead><tr><th>Role</th><th>How it is obtained</th><th>What it can do</th></tr></thead>
<tbody>
<tr><td><code>customer</code></td><td>Created by <code>POST /api/auth/register</code></td><td>Manage own profile, browse products, place and read own orders, read own payments and notifications</td></tr>
<tr><td><code>admin</code></td><td>Seeded at startup from <code>ADMIN_EMAIL</code> / <code>ADMIN_PASSWORD</code></td><td>All customer actions, plus product writes, user listing, every customer's orders and fulfilment status changes</td></tr>
</tbody></table>
<div class="note"><b>Local demo account.</b> <code>admin@karvan.store</code> / <code>KarvanAdmin!2026</code>. These values are configured for the local Compose and Kubernetes stacks only. They live in <code>.env.example</code> and the local Kubernetes Secret and must be replaced before any public deployment.</div>
<p>Passwords are hashed with Argon2id and never returned. The seeded account is created only if no user with that email exists. Refresh tokens are stateless; revoking one before expiry would need a denylist and is listed as future work in the report.</p>

<h2 class="chapter">3. Conventions and errors</h2>
<table>
<thead><tr><th>Area</th><th>Convention</th></tr></thead>
<tbody>
<tr><td>Content type</td><td><code>application/json</code> for requests and responses. Timestamps are UTC ISO 8601 strings.</td></tr>
<tr><td>Money</td><td>Integer minor units in <code>price_cents</code>, <code>subtotal_cents</code>, <code>shipping_cents</code>, <code>total_cents</code>, <code>amount_cents</code> and <code>line_total_cents</code>. Currency is <code>USD</code>; orders currently accept USD only.</td></tr>
<tr><td>Identifiers</td><td>Opaque, prefixed strings: <code>usr_…</code>, <code>prd_…</code>, <code>ord_…</code>, <code>pay_…</code>, <code>ntf_…</code>, <code>evt_…</code>. Do not parse them.</td></tr>
<tr><td>Pagination</td><td>Query parameters <code>page</code> (≥ 1) and <code>limit</code> (1–100, default 20). Responses are <code>{items, page, limit, total, pages}</code>; <code>pages</code> is 0 for an empty result.</td></tr>
<tr><td>Shipping</td><td>A flat 599 cents below a 10,000-cent subtotal; free at or above 10,000 cents.</td></tr>
<tr><td>Errors</td><td><code>{"detail": "…"}</code> for handled errors. Validation failures (422) use FastAPI's <code>{"detail": [{"loc", "msg", "type"}]}</code>. <code>X-Request-ID</code> is echoed on every response and forwarded to downstream services when supplied.</td></tr>
</tbody></table>
<p><b>Order statuses.</b> A new order is written as <code>PAYMENT_PENDING</code>, then the response reports <code>PAID</code> or <code>PAYMENT_FAILED</code>. Admins may apply only these transitions: <code>PAYMENT_FAILED → CANCELLED</code>, <code>PAID → SHIPPED</code>, <code>SHIPPED → DELIVERED</code>. Invalid transitions return <code>409</code>. Every transition appends an item to <code>events</code>.</p>
<table>
<thead><tr><th>Status</th><th>Meaning in this API</th></tr></thead>
<tbody>
<tr><td><code>201</code></td><td>Resource created. For <code>POST /api/orders</code> this includes orders whose payment failed; inspect <code>status</code> and <code>payment</code>. For <code>POST /api/payments</code> a declined card is also 201 with <code>status: "failed"</code>.</td></tr>
<tr><td><code>200</code></td><td>Read succeeded, or an idempotent payment replay returned the stored payment.</td></tr>
<tr><td><code>204</code></td><td>The operation succeeded and no body is returned (password change, product delete).</td></tr>
<tr><td><code>401 / 403</code></td><td>Not signed in / signed in but not allowed (wrong role, or reading another user's private resource).</td></tr>
<tr><td><code>404</code></td><td>Unknown id, slug or order. Order and notification reads hide other customers' records behind 404/403 respectively.</td></tr>
<tr><td><code>409</code></td><td>Duplicate email, SKU or slug; idempotency key reused for a different payment request; invalid order-status transition.</td></tr>
<tr><td><code>422</code></td><td>Body or query failed validation, including unknown fields and invalid enum values.</td></tr>
<tr><td><code>503</code></td><td>A required dependency (catalog, database or payment processor) is unavailable. The gateway itself only returns 502/504 on transport failure.</td></tr>
</tbody></table>

<h2 class="chapter">4. Payment test tokens</h2>
<p>Payment behaviour is selected with <code>payment_token</code>. The Order Service forwards the same token, retries only transport failures and 5xx responses, and never retries a decline. <code>tok_timeout</code> exists to prove that retries are safe: the payment is committed and the response is then delayed, so the retry with the same <code>Idempotency-Key</code> finds it instead of charging twice.</p>
<table>
<thead><tr><th>Token</th><th>Payment response</th><th>Stored payment</th><th>Order result</th><th>Retried by Order Service?</th></tr></thead>
<tbody>
<tr><td><code>tok_success</code></td><td>201, <code>succeeded</code></td><td>Yes</td><td><code>PAID</code></td><td>No</td></tr>
<tr><td><code>tok_declined</code></td><td>201, <code>failed</code> · <code>card_declined</code></td><td>Yes</td><td><code>PAYMENT_FAILED</code></td><td>No</td></tr>
<tr><td><code>tok_insufficient_funds</code></td><td>201, <code>failed</code> · <code>insufficient_funds</code></td><td>Yes</td><td><code>PAYMENT_FAILED</code></td><td>No</td></tr>
<tr><td><code>tok_timeout</code></td><td>201, <code>succeeded</code> after a delay (default 4s)</td><td>Yes, committed before the delay</td><td><code>PAID</code> after one replay</td><td>Yes, on client timeout</td></tr>
<tr><td><code>tok_error</code></td><td>503, <code>Retry-After: 1</code></td><td>No</td><td><code>PAYMENT_FAILED</code> · <code>payment_service_unavailable</code></td><td>Yes, up to 3 attempts; failure counts toward the circuit breaker</td></tr>
</tbody></table>
<p>An <code>Idempotency-Key</code> is required on every <code>POST /api/payments</code>; the Order Service uses the order id. Repeating the key with the same <code>order_id</code>, <code>amount_cents</code>, <code>currency</code> and user returns the stored payment with HTTP 200 without charging again. Reusing a key for a different request returns 409. Direct callers may generate their own key (for example a UUID).</p>
<div class="note"><b>What the caller sees after a failed payment.</b> The order remains stored with <code>PAYMENT_FAILED</code>, the failed payment id when a payment was recorded, and a failure code. The outbox publishes <code>order.payment_failed</code>, so the customer receives an email explaining that no charge was completed and that they can try again. A fresh <code>POST /api/orders</code> starts a new order and a new payment.</div>
"""
    )

    # Endpoint index, quick start, service sections and appendix are appended below.
    sections.append('<h2 class="chapter">5. Endpoint index</h2>')
    sections.append(
        f'<p>All {len(all_ops)} business operations, in the order they are documented. '
        '“Signed-in” means any valid bearer token; ownership and role restrictions are stated per operation.</p>'
    )
    sections.append(endpoint_index_rows(all_ops))

    sections.append(
        r"""
<h2 class="chapter">6. Quick start</h2>
<p>The shortest path through the system is a registration, a catalog read, one paid order and the notification record that follows. The commands run against the gateway on <code>localhost:8080</code> and always send the Kubernetes host header, which Docker Compose ignores.</p>
<pre><code>BASE=http://localhost:8080
ACCEPT='Accept: application/json'
HOST='Host: karvan.local'

# 1. Create a customer (use a fresh email each time)
TOKEN=$(curl -s -X POST "$BASE/api/auth/register" \
  -H "$HOST" -H "$ACCEPT" -H 'Content-Type: application/json' \
  -d '{"email":"maya@example.com","password":"correct-horse-9","full_name":"Maya Buyer"}' \
  | jq -r .access_token)

# 2. Browse the seeded catalog
curl -s "$BASE/api/products?q=lamp&amp;in_stock=true" -H "$HOST" | jq '.items[] | {id, name, price_cents}'

# 3. Place an order; 201 can still mean a failed payment, so check .status
ORDER=$(curl -s -X POST "$BASE/api/orders" \
  -H "$HOST" -H "$ACCEPT" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'X-Request-ID: quickstart-1' \
  -d '{"items":[{"product_id":"prd_linen_mat","quantity":1},{"product_id":"prd_field_notes","quantity":2}],
       "shipping":{"full_name":"Maya Buyer","address_line":"12 Niloofar Street","city":"Tehran",
                   "postal_code":"1234567890","country":"IR"},
       "payment_token":"tok_success"}')
echo "$ORDER" | jq '{id, status, subtotal_cents, shipping_cents, total_cents}'
ORDER_ID=$(echo "$ORDER" | jq -r .id)

# 4. The email is asynchronous. Poll the notification record until it is sent.
sleep 2
curl -s "$BASE/api/notifications?order_id=$ORDER_ID" \
  -H "$HOST" -H "Authorization: Bearer $TOKEN" \
  | jq '.items[0] | {status, subject, recipient_email}'</code></pre>
<p>The same request is visible in the Mailpit web UI at <code>http://localhost:8025</code> (Docker Compose), or after <code>kubectl -n karvan port-forward svc/mailpit 8025:8025</code> on Kubernetes. The Order Service queues <code>order.paid</code> through its transactional outbox; the publisher and the Notification consumer normally deliver within a second or two.</p>
<div class="note"><b>Retrying a timed-out order.</b> Replace <code>tok_success</code> with <code>tok_timeout</code>. The Order Service’s first payment call gives up after 1.5 seconds; its second attempt reuses the same idempotency key and receives the already-stored payment. Check with <code>GET /api/payments?order_id=$ORDER_ID</code>: there is exactly one payment.</div>
"""
    )

    for index, service in enumerate(SERVICES, start=7):
        spec = specs[service["key"]]
        own_ops = [
            (service["key"], path, method, op)
            for path, operations in spec["paths"].items()
            for method, op in operations.items()
            if method.lower() in ("get", "post", "patch", "put", "delete")
            and path not in ("/health", "/ready")
            and set(op.get("tags", [])) & {"operations", "health"} == set()
        ]
        sections.append(f'<h2 class="chapter">{index}. {esc(service["title"])}</h2>')
        sections.append(
            f'<div class="service-banner"><span class="big">{esc(service["title"])}</span>'
            f'<span class="small">port {service["port"]} · {service["db"]}</span>'
            f'<span class="route">{service["prefix"]}</span></div>'
        )
        sections.append(f"<p>{esc(service['intro'])}</p>")
        for _, path, method, op in own_ops:
            sections.append(render_endpoint(spec, service["key"], path, method, op))

    sections.append('<h2 class="chapter">Appendix A · Schema reference</h2>')
    sections.append(
        "<p>Field-level reference for every named request and response model in the five OpenAPI documents. Required fields are marked <b>yes</b>; types and constraints are copied from the Pydantic definitions. Shared list wrappers follow the same shape described in section 3.</p>"
    )
    sections.append(schema_appendix(specs))
    sections.append(
            '<p class="small muted" style="margin-top:8mm">End of reference. OpenAPI documents: <code>docs/openapi/*.json</code>. Prepared for Karvan 1.0.0.</p>'
    )

    inner_html = "\n".join(sections)
    # Let the explanatory front matter flow; only the five service chapters,
    # quick start and schema appendix start on a fresh page.
    import re as _re

    inner_html = _re.sub(r'<h2 class="chapter">([2-6])\.', r"<h2>\1.", inner_html)
    body_html = raw_body("Karvan API Documentation", inner_html)
    cover = cover_html(
        doc_no="03 / API REFERENCE",
        kicker="API reference · version 1.0.0",
        title="Karvan<br>service APIs",
        subtitle="Endpoints, payloads and authentication for the five services behind the storefront.",
        note_lines=["REST over HTTP/JSON", f"{len(all_ops)} business endpoints · 5 services", "OpenAPI 3.1"],
    )
    cover_path = SRC / "api-cover.html"
    body_path = SRC / "api-body.html"
    cover_path.write_text(cover, encoding="utf-8", newline="\n")
    body_path.write_text(body_html, encoding="utf-8", newline="\n")
    build_pdf(
        cover_html_path=cover_path,
        body_html_path=body_path,
        output_path=PDF,
        header_left="Karvan · API reference",
        header_right="Version 1.0.0 · December 2026",
        footer_left="Karvan service APIs · REST reference",
        title="Karvan API Documentation",
        subject="API contracts for the Karvan microservices",
    )


if __name__ == "__main__":
    main()
