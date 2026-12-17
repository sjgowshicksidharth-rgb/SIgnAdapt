import { apiRequest, fetchWithAuth, ApiError } from './api.js';

export async function transcribeVoice(
  audioFileOrBlob,
  { filename = null, language = 'en', signal, timeoutMs = 45000, getAccessTokenSilently = null } = {}
) {
  const formData = new FormData();
  if (audioFileOrBlob) {
    const resolvedName =
      filename ||
      (typeof audioFileOrBlob.name === 'string' && audioFileOrBlob.name) ||
      'mic-recording.wav';
    formData.append('file', audioFileOrBlob, resolvedName);
  }

  const query = language ? `?language=${encodeURIComponent(language)}` : '';
  return apiRequest(
    `/api/v1/voice${query}`,
    {
      method: 'POST',
      body: formData,
      signal,
      timeoutMs,
    },
    getAccessTokenSilently
  );
}

export async function synthesizeSpeech(
  { text, language = 'en' },
  { signal, timeoutMs = 20000, getAccessTokenSilently = null } = {}
) {
  const response = await fetchWithAuth(
    '/api/v1/speech',
    {
      method: 'POST',
      body: JSON.stringify({ text, language }),
      signal,
      timeoutMs,
    },
    getAccessTokenSilently
  );

  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const errObj = data?.error;
    throw new ApiError(
      errObj?.message || data?.detail || `TTS request failed with status ${response.status}.`,
      {
        status: response.status,
        code: errObj?.code || `http_${response.status}`,
        details: errObj?.details || null,
        requestId: errObj?.request_id || null,
      }
    );
  }

  return response.blob();
}

export default {
  transcribeVoice,
  synthesizeSpeech,
};
