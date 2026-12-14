import test from 'node:test';
import assert from 'node:assert/strict';
import { apiRequest, fetchWithAuth, isTrustedApiUrl, ApiError } from '../src/services/api.js';

test('isTrustedApiUrl only trusts configured API origin', () => {
  assert.equal(isTrustedApiUrl('/api/v1/text'), true);
  assert.equal(isTrustedApiUrl('http://127.0.0.1:8000/api/v1/text'), true);
  assert.equal(isTrustedApiUrl('https://evil.example.com/steal-token'), false);
  assert.equal(isTrustedApiUrl('http://localhost:9999/api/v1/text'), false);
});

test('fetchWithAuth attaches token only for trusted origin and preserves FormData boundary', async () => {
  const calls = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, headers: init.headers, body: init.body });
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };

  try {
    const tokenFn = async () => 'test-jwt-token';

    // 1. Trusted FormData upload: token attached, Content-Type NOT forced
    const fd = new FormData();
    fd.append('file', new Blob(['abc'], { type: 'text/plain' }), 'sample.txt');
    await fetchWithAuth('/api/v1/sign', { method: 'POST', body: fd }, tokenFn);
    assert.equal(calls[0].headers.get('Authorization'), 'Bearer test-jwt-token');
    assert.equal(calls[0].headers.has('Content-Type'), false);

    // 2. Untrusted external URL: token NOT attached
    await fetchWithAuth('https://untrusted.example.org/data', { method: 'GET' }, tokenFn);
    assert.equal(calls[1].headers.has('Authorization'), false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('apiRequest handles backend offline, timeout, and cancellation', async () => {
  const originalFetch = globalThis.fetch;

  try {
    // 1. Backend offline
    globalThis.fetch = async () => {
      throw new TypeError('fetch failed');
    };
    await assert.rejects(
      () => apiRequest('/api/v1/models/status'),
      (err) => err instanceof ApiError && err.isNetworkError === true && err.code === 'network_error'
    );

    // 2. Timeout
    globalThis.fetch = async (_url, init) =>
      new Promise((_, reject) => {
        init.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
      });
    await assert.rejects(
      () => apiRequest('/api/v1/text', { method: 'POST', body: '{}', timeoutMs: 25 }),
      (err) => err instanceof ApiError && err.isTimeout === true && err.code === 'request_timeout'
    );

    // 3. Cancellation (e.g. mode switch)
    const controller = new AbortController();
    const promise = apiRequest('/api/v1/text', { method: 'POST', body: '{}', signal: controller.signal, timeoutMs: 5000 });
    controller.abort();
    await assert.rejects(
      () => promise,
      (err) => err instanceof ApiError && err.isCancelled === true && err.code === 'request_cancelled'
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});
