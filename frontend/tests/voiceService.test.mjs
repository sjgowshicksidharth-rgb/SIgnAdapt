import test from 'node:test';
import assert from 'node:assert/strict';
import { transcribeVoice, synthesizeSpeech } from '../src/services/voiceService.js';
import { ApiError } from '../src/services/api.js';

test('transcribeVoice uploads WAV Blob with language and supports cancellation', async () => {
  const calls = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return new Response(
      JSON.stringify({ status: 'transcribed', transcript: 'help me', language: 'en' }),
      { status: 200 }
    );
  };

  try {
    const wavBlob = new Blob([new Uint8Array([82, 73, 70, 70])], { type: 'audio/wav' });
    const res = await transcribeVoice(wavBlob, { filename: 'mic-recording.wav', language: 'ta' });
    assert.equal(res.status, 'transcribed');
    assert.ok(calls[0].url.includes('/api/v1/voice?language=ta'));
    assert.equal(calls[0].init.headers.has('Content-Type'), false);
    assert.equal(calls[0].init.body.get('file').name, 'mic-recording.wav');

    // Cancellation
    globalThis.fetch = async (_url, init) =>
      new Promise((_, reject) => {
        init.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
      });
    const controller = new AbortController();
    const pending = transcribeVoice(wavBlob, { signal: controller.signal });
    controller.abort();
    await assert.rejects(() => pending, (err) => err instanceof ApiError && err.isCancelled === true);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('synthesizeSpeech throws structured ApiError on 503 and returns Blob on 200', async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({ error: { code: 'tts_provider_unavailable', message: 'Unavailable' } }),
        { status: 503 }
      );
    await assert.rejects(
      () => synthesizeSpeech({ text: 'hello', language: 'ta' }),
      (err) => err instanceof ApiError && err.status === 503 && err.code === 'tts_provider_unavailable'
    );

    globalThis.fetch = async () => new Response(new Uint8Array([82, 73, 70, 70]), { status: 200 });
    const blob = await synthesizeSpeech({ text: 'hello', language: 'en' });
    assert.equal(blob.size, 4);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
