from collections.abc import Iterable

import httpx

from karvan_common.resilience import RetryPolicy, call_with_retry


def is_retryable_response(response: httpx.Response, retry_statuses: Iterable[int] = (502, 503, 504)) -> bool:
    return response.status_code in set(retry_statuses)


def send_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    policy: RetryPolicy,
    **kwargs,
) -> httpx.Response:
    """Send an HTTP request, retrying timeouts, transport errors and selected 5xx codes."""
    return call_with_retry(
        lambda: client.request(method, url, **kwargs),
        policy=policy,
        is_retryable=lambda response: is_retryable_response(response, policy.retry_statuses),
    )
