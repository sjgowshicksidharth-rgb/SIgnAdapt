import { apiRequest } from './api';

export async function getLearningResources({ getAccessTokenSilently, signal } = {}) {
  return apiRequest('/api/v1/learning/resources', {
    method: 'GET',
    getAccessTokenSilently,
    signal,
    timeoutMs: 10000,
  });
}
