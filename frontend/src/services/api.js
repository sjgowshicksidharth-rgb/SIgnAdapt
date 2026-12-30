/**
 * SignAdapt API Client Helper
 * - Attaches Auth0 Bearer tokens ONLY to the trusted configured API origin.
 * - Preserves multipart FormData boundaries (never forces Content-Type on FormData).
 * - Supports request timeouts, AbortSignal cancellation, and structured backend error parsing.
 */

export const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const DEFAULT_TIMEOUT_MS = 10000;

export class ApiError extends Error {
  constructor(message, {
    status = 0,
    code = 'api_error',
    details = null,
    requestId = null,
    isCancelled = false,
    isTimeout = false,
    isNetworkError = false,
  } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
    this.isCancelled = isCancelled;
    this.isTimeout = isTimeout;
    this.isNetworkError = isNetworkError;
  }
}

export function isTrustedApiUrl(targetUrl) {
  try {
    const trusted = new URL(API_BASE_URL);
    const resolved = new URL(targetUrl, API_BASE_URL);
    return resolved.origin === trusted.origin;
  } catch {
    return false;
  }
}

function buildAbortController(externalSignal, timeoutMs) {
  const controller = new AbortController();
  let timedOut = false;
  let externalAborted = false;

  const onExternalAbort = () => {
    externalAborted = true;
    controller.abort(externalSignal?.reason);
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      externalAborted = true;
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }

  const timerId =
    timeoutMs > 0
      ? setTimeout(() => {
          timedOut = true;
          controller.abort(new Error('Request timeout'));
        }, timeoutMs)
      : null;

  return {
    signal: controller.signal,
    wasTimedOut: () => timedOut,
    wasExternalAbort: () => externalAborted,
    cleanup: () => {
      if (timerId !== null) {
        clearTimeout(timerId);
      }
      if (externalSignal) {
        externalSignal.removeEventListener('abort', onExternalAbort);
      }
    },
  };
}

export async function fetchWithAuth(endpoint, options = {}, getAccessTokenSilently = null) {
  const url = endpoint.startsWith('http') ? endpoint : `${API_BASE_URL}${endpoint.startsWith('/') ? '' : '/'}${endpoint}`;
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const tokenGetter = typeof getAccessTokenSilently === 'function'
    ? getAccessTokenSilently
    : options.getAccessTokenSilently;

  let normalizedBody = options.body;
  if (
    normalizedBody !== undefined &&
    normalizedBody !== null &&
    !isFormData &&
    typeof normalizedBody !== 'string' &&
    !(typeof Blob !== 'undefined' && normalizedBody instanceof Blob) &&
    !(typeof ArrayBuffer !== 'undefined' && normalizedBody instanceof ArrayBuffer) &&
    !(typeof URLSearchParams !== 'undefined' && normalizedBody instanceof URLSearchParams)
  ) {
    normalizedBody = JSON.stringify(normalizedBody);
  }

  const headers = new Headers(options.headers || {});
  if (isFormData) {
    // Browser must set multipart/form-data with its own boundary.
    headers.delete('Content-Type');
  } else if (!headers.has('Content-Type') && normalizedBody !== undefined) {
    headers.set('Content-Type', 'application/json');
  }

  if (typeof tokenGetter === 'function' && isTrustedApiUrl(url)) {
    try {
      const audience = import.meta.env?.VITE_AUTH0_AUDIENCE;
      const token = await tokenGetter({
        authorizationParams: audience ? { audience } : undefined,
      });
      if (token) {
        headers.set('Authorization', `Bearer ${token}`);
      }
    } catch (err) {
      console.warn('[SignAdapt API] Silent token acquisition failed:', err?.error || err?.message || err);
      throw new ApiError(
        'Your session needs to be refreshed to access protected data. Please log out and sign in again.',
        {
          status: 401,
          code: err?.error || 'token_acquisition_failed',
          details: err?.message || null,
        }
      );
    }
  }

  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const abortCtx = buildAbortController(options.signal, timeoutMs);

  const fetchOptions = {
    ...options,
    body: normalizedBody,
    headers,
    signal: abortCtx.signal,
  };
  delete fetchOptions.timeoutMs;
  delete fetchOptions.getAccessTokenSilently;

  try {
    return await fetch(url, fetchOptions);
  } catch (err) {
    if (abortCtx.wasExternalAbort()) {
      throw new ApiError('Request was cancelled.', {
        code: 'request_cancelled',
        isCancelled: true,
      });
    }
    if (abortCtx.wasTimedOut()) {
      throw new ApiError(`Request timed out after ${timeoutMs} ms.`, {
        code: 'request_timeout',
        isTimeout: true,
      });
    }
    throw new ApiError('Unable to reach the SignAdapt backend. Verify the FastAPI server is running.', {
      code: 'network_error',
      isNetworkError: true,
      details: err?.message || null,
    });
  } finally {
    abortCtx.cleanup();
  }
}

export async function apiRequest(endpoint, options = {}, getAccessTokenSilently = null) {
  const response = await fetchWithAuth(endpoint, options, getAccessTokenSilently);
  const data = await response.json().catch(() => null);

  if (!response.ok) {
    const errObj = data?.error;
    const message =
      errObj?.message ||
      (typeof data?.detail === 'string' ? data.detail : null) ||
      `Request failed with status ${response.status}.`;
    throw new ApiError(message, {
      status: response.status,
      code: errObj?.code || `http_${response.status}`,
      details: errObj?.details || null,
      requestId: errObj?.request_id || null,
    });
  }

  return data;
}

export default {
  fetchWithAuth,
  apiRequest,
  ApiError,
  isTrustedApiUrl,
  API_BASE_URL,
};
