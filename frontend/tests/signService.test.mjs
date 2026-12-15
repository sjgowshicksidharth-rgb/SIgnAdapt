import test from 'node:test';
import assert from 'node:assert/strict';
import { recognizeSign } from '../src/services/signService.js';
import { ApiError } from '../src/services/api.js';

test('recognizeSign sends FormData with camera Blob filename and handles cancellation', async () => {
  const calls = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return new Response(
      JSON.stringify({
        status: 'recognized',
        english_caption: 'help me',
        raw_softmax_score: 0.75,
        rejection_validated: false,
      }),
      { status: 200 }
    );
  };

  try {
    const fakeCameraBlob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: 'video/webm' });
    const res = await recognizeSign(fakeCameraBlob, { filename: 'camera-capture.webm' });
    assert.equal(res.status, 'recognized');
    assert.equal(calls[0].init.headers.has('Content-Type'), false);
    const uploaded = calls[0].init.body.get('file');
    assert.equal(uploaded.name, 'camera-capture.webm');

    // Cancellation path
    globalThis.fetch = async (_url, init) =>
      new Promise((_, reject) => {
        init.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
      });
    const controller = new AbortController();
    const pending = recognizeSign(fakeCameraBlob, { signal: controller.signal });
    controller.abort();
    await assert.rejects(
      () => pending,
      (err) => err instanceof ApiError && err.isCancelled === true
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});
