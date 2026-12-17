import { apiRequest } from './api';

export async function getAvatarStatus({ getAccessTokenSilently, signal } = {}) {
  return apiRequest('/api/v1/avatar/status', {
    method: 'GET',
    getAccessTokenSilently,
    signal,
    timeoutMs: 10000,
  });
}

export async function getAvatarTestPlan({ getAccessTokenSilently, signal } = {}) {
  return apiRequest('/api/v1/avatar/test-plan', {
    method: 'GET',
    getAccessTokenSilently,
    signal,
    timeoutMs: 10000,
  });
}

export async function getAvatarPhrasePlan(
  { text, language = 'en', phraseId = null },
  { getAccessTokenSilently, signal } = {}
) {
  return apiRequest('/api/v1/avatar/plan', {
    method: 'POST',
    body: {
      text,
      language,
      phrase_id: phraseId,
    },
    getAccessTokenSilently,
    signal,
    timeoutMs: 10000,
  });
}
