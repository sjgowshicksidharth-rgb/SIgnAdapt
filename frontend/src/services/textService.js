import { apiRequest } from './api';

export async function getHealth({ signal, timeoutMs } = {}) {
  return apiRequest('/health', { method: 'GET', signal, timeoutMs });
}

export async function getModelsStatus({ signal, timeoutMs } = {}) {
  return apiRequest('/api/v1/models/status', { method: 'GET', signal, timeoutMs });
}

export async function getPilotPhrases({ signal, timeoutMs } = {}) {
  return apiRequest('/api/v1/phrases', { method: 'GET', signal, timeoutMs });
}

export async function processText(
  {
    text,
    sourceLanguage = 'en',
    targetLanguage = null,
    requestedAction = 'process',
    confirmedEnglish = null,
  },
  { signal, timeoutMs, getAccessTokenSilently = null } = {}
) {
  return apiRequest(
    '/api/v1/text',
    {
      method: 'POST',
      body: JSON.stringify({
        text,
        source_language: sourceLanguage,
        target_language: targetLanguage,
        requested_action: requestedAction,
        confirmed_english: confirmedEnglish,
      }),
      signal,
      timeoutMs,
    },
    getAccessTokenSilently
  );
}

export default {
  getHealth,
  getModelsStatus,
  getPilotPhrases,
  processText,
};
