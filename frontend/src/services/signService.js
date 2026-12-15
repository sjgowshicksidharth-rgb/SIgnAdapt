import { apiRequest } from './api.js';

export async function recognizeSign(
  fileOrBlob,
  { filename = null, signal, timeoutMs = 45000, getAccessTokenSilently = null } = {}
) {
  const formData = new FormData();
  if (fileOrBlob) {
    const resolvedName =
      filename ||
      (typeof fileOrBlob.name === 'string' && fileOrBlob.name) ||
      (fileOrBlob.type && fileOrBlob.type.includes('mp4') ? 'sign-recording.mp4' : 'sign-recording.webm');
    formData.append('file', fileOrBlob, resolvedName);
  }

  return apiRequest(
    '/api/v1/sign',
    {
      method: 'POST',
      body: formData,
      signal,
      timeoutMs,
    },
    getAccessTokenSilently
  );
}

export default {
  recognizeSign,
};
