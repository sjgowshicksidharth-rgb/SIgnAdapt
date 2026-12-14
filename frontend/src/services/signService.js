import { apiRequest } from './api';

export async function recognizeSign(
  file,
  { signal, timeoutMs, getAccessTokenSilently = null } = {}
) {
  const formData = new FormData();
  if (file) {
    formData.append('file', file);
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
