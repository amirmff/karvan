import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Rate, Trend } from 'k6/metrics';

const BASE_URL = __ENV.KARVAN_BASE_URL || 'http://localhost:8080';
const HOST_HEADER = __ENV.KARVAN_HOST || 'karvan.local';
const TARGET_VUS = Number(__ENV.VUS || 30);
const RAMP_UP = __ENV.RAMP_UP || '20s';
const HOLD = __ENV.HOLD || '90s';
const RAMP_DOWN = __ENV.RAMP_DOWN || '15s';

const COMMON_HEADERS = { Host: HOST_HEADER, Accept: 'application/json' };

const browseDuration = new Trend('browse_duration', true);
const orderDuration = new Trend('order_duration', true);
const accountDuration = new Trend('account_duration', true);
const orderSuccess = new Rate('order_success');
const ordersCreated = new Counter('orders_created');

export const options = {
  scenarios: {
    shoppers: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: RAMP_UP, target: TARGET_VUS },
        { duration: HOLD, target: TARGET_VUS },
        { duration: RAMP_DOWN, target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
  thresholds: {
    checks: ['rate>0.99'],
    http_req_failed: ['rate<0.02'],
    http_req_duration: ['p(95)<800', 'p(99)<2000'],
    browse_duration: ['p(95)<400'],
    order_duration: ['p(95)<1500'],
    account_duration: ['p(95)<750'],
    order_success: ['rate>0.98'],
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

function jsonHeaders(token) {
  const headers = { ...COMMON_HEADERS, 'Content-Type': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

function randomInt(min, max) {
  return Math.floor(Math.random() * (max - min + 1)) + min;
}

function pickProducts(products) {
  const firstIndex = randomInt(0, products.length - 1);
  if (Math.random() < 0.55 || products.length === 1) return [products[firstIndex]];
  let secondIndex = randomInt(0, products.length - 1);
  if (secondIndex === firstIndex) secondIndex = (firstIndex + 1) % products.length;
  return [products[firstIndex], products[secondIndex]];
}

export function setup() {
  const response = http.get(`${BASE_URL}/api/products?limit=100`, { headers: COMMON_HEADERS });
  if (response.status !== 200) {
    throw new Error(`catalog is not ready: HTTP ${response.status}`);
  }
  const wanted = [
    'prd_linen_mat',
    'prd_walnut_stand',
    'prd_arc_lamp',
    'prd_mech_keyboard',
    'prd_field_notes',
    'prd_espresso_cups',
    'prd_cable_tray',
    'prd_canvas_tote',
    'prd_fountain_pen',
    'prd_wool_throw',
    'prd_planter',
    'prd_tumbler',
  ];
  const products = response
    .json('items')
    .filter((item) => wanted.includes(item.id) && item.stock >= 2)
    .map((item) => ({ id: item.id, name: item.name, price_cents: item.price_cents }));
  if (products.length < 4) {
    throw new Error('not enough seeded products for the load test');
  }
  const health = http.get(`${BASE_URL}/health`, { headers: COMMON_HEADERS });
  if (health.status !== 200) throw new Error(`gateway is not ready: HTTP ${health.status}`);
  return { products };
}

// Each VU keeps its own account and token so Argon2 hashing is not repeated every iteration.
let session = null;

function ensureSession() {
  if (session) return session;
  const suffix = `${__VU}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const email = `load-${suffix}@example.com`;
  const password = 'LoadTest!2026';
  const response = http.post(
    `${BASE_URL}/api/auth/register`,
    JSON.stringify({ email, password, full_name: `Load VU ${__VU}` }),
    { headers: jsonHeaders(), tags: { endpoint: 'register' } },
  );
  const registered = check(response, {
    'register returns 201': (res) => res.status === 201,
  });
  if (!registered) {
    throw new Error(`registration failed for VU ${__VU}: HTTP ${response.status} ${response.body}`);
  }
  const body = response.json();
  session = { token: body.access_token, email };
  return session;
}

export default function (data) {
  let current = ensureSession();
  const roll = Math.random();

  if (roll < 0.62) {
    const queries = ['', '?q=lamp', '?category=Desk', '?sort=price_asc&limit=12', '?in_stock=true&max_price=9000'];
    const query = queries[randomInt(0, queries.length - 1)];
    const response = http.get(`${BASE_URL}/api/products${query}`, {
      headers: COMMON_HEADERS,
      tags: { endpoint: 'catalog' },
    });
    browseDuration.add(response.timings.duration);
    check(response, {
      'catalog returns 200': (res) => res.status === 200,
      'catalog returns products': (res) => res.status === 200 && Array.isArray(res.json('items')),
    });
    sleep(Math.random() * 0.5 + 0.2);
    return;
  }

  if (roll < 0.9) {
    const selected = pickProducts(data.products);
    const payload = {
      items: selected.map((product) => ({ product_id: product.id, quantity: 1 })),
      shipping: {
        full_name: `Load VU ${__VU}`,
        address_line: '20 Load Test Street',
        city: 'Tehran',
        postal_code: '1234567890',
        country: 'IR',
      },
      payment_token: 'tok_success',
    };
    const response = http.post(`${BASE_URL}/api/orders`, JSON.stringify(payload), {
      headers: jsonHeaders(current.token),
      tags: { endpoint: 'order_create' },
    });
    orderDuration.add(response.timings.duration);
    const paid =
      response.status === 201 && response.json('status') === 'PAID'
        ? true
        : false;
    orderSuccess.add(paid);
    if (paid) ordersCreated.add(1);
    check(response, {
      'order returns 201': (res) => res.status === 201,
      'order is paid': (res) => res.status === 201 && res.json('status') === 'PAID',
    });
    if (response.status === 401) session = null;
    sleep(Math.random() * 0.5 + 0.2);
    return;
  }

  const response = http.get(`${BASE_URL}/api/orders?limit=5`, {
    headers: jsonHeaders(current.token),
    tags: { endpoint: 'order_list' },
  });
  accountDuration.add(response.timings.duration);
  check(response, {
    'order list returns 200': (res) => res.status === 200,
  });
  if (response.status === 401) session = null;
  sleep(Math.random() * 0.4 + 0.15);
}
