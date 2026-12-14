import { apiRequest } from './api';

export async function transcribeVoice(
  audioFileOrBlob,
  { signal, timeoutMs, getAccessTokenSilently = null } = {}
) {
  const formData = new FormData();
  if (audioFileOrBlob) {
    formData.append('file', audioFileOrBlob);
  }

  return apiRequest(
    '/api/v1/voice',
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
  { text, language = 'en-IN' },
  { signal, timeoutMs, getAccessTokenSilently = null } = {}
) {
  return apiRequest(
    '/api/v1/speech',
    {
      method: 'POST',
      body: JSON.stringify({ text, language }),
      signal,
      timeoutMs,
    },
    getAccessTokenSilently
  );
}

export default {
  transcribeVoice,
  synthesizeSpeech,
};
