import { apiRequest } from './api.js';

export const GUEST_PROGRESS_STORAGE_KEY = 'signadapt_guest_progress_v1';
const MAX_GUEST_EVENTS = 100;

export const DEFAULT_PREFERENCES = {
  tts_enabled: true,
  prefer_avatar: false,
  captions_enabled: true,
  reduced_motion: false,
  notifications_enabled: true,
};

export function createEmptyProgress(scope = 'guest') {
  return {
    user_scope: scope,
    attempt_count: 0,
    target_match_count: 0,
    different_prediction_count: 0,
    uncertain_count: 0,
    insufficient_motion_count: 0,
    completed_lessons: [],
    completed_lesson_count: 0,
    recent_events: [],
    preferences: { ...DEFAULT_PREFERENCES },
    updated_at: null,
  };
}

function summarizeGuestRecord(record) {
  const events = Array.isArray(record?.events) ? record.events : [];
  const completed = Array.isArray(record?.completed_lessons) ? record.completed_lessons : [];
  const prefs = { ...DEFAULT_PREFERENCES, ...(record?.preferences || {}) };

  const counts = {
    matched_target: 0,
    different_prediction: 0,
    uncertain: 0,
    insufficient_motion: 0,
  };
  for (const evt of events) {
    if (evt.outcome in counts) counts[evt.outcome] += 1;
  }

  return {
    user_scope: 'guest',
    attempt_count: events.length,
    target_match_count: counts.matched_target,
    different_prediction_count: counts.different_prediction,
    uncertain_count: counts.uncertain,
    insufficient_motion_count: counts.insufficient_motion,
    completed_lessons: completed,
    completed_lesson_count: completed.length,
    recent_events: events.slice(-20).reverse(),
    preferences: prefs,
    updated_at: record?.updated_at || null,
  };
}

function readGuestRaw(storage = typeof localStorage !== 'undefined' ? localStorage : null) {
  if (!storage) return { events: [], completed_lessons: [], preferences: { ...DEFAULT_PREFERENCES }, updated_at: null };
  try {
    const raw = storage.getItem(GUEST_PROGRESS_STORAGE_KEY);
    if (!raw) return { events: [], completed_lessons: [], preferences: { ...DEFAULT_PREFERENCES }, updated_at: null };
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object'
      ? parsed
      : { events: [], completed_lessons: [], preferences: { ...DEFAULT_PREFERENCES }, updated_at: null };
  } catch {
    return { events: [], completed_lessons: [], preferences: { ...DEFAULT_PREFERENCES }, updated_at: null };
  }
}

function writeGuestRaw(record, storage = typeof localStorage !== 'undefined' ? localStorage : null) {
  if (!storage) return;
  try {
    storage.setItem(GUEST_PROGRESS_STORAGE_KEY, JSON.stringify(record));
  } catch {
    // Ignore storage quota errors in guest browser mode
  }
}

export function clearGuestProgress(storage = typeof localStorage !== 'undefined' ? localStorage : null) {
  if (!storage) return createEmptyProgress('guest');
  try {
    storage.removeItem(GUEST_PROGRESS_STORAGE_KEY);
  } catch {
    // Ignore errors
  }
  return createEmptyProgress('guest');
}

export async function loadProgress({ isAuthenticated, getAccessTokenSilently, storage } = {}) {
  if (isAuthenticated && getAccessTokenSilently) {
    return apiRequest(
      '/api/v1/progress',
      {
        method: 'GET',
        timeoutMs: 10000,
      },
      getAccessTokenSilently
    );
  }
  return summarizeGuestRecord(readGuestRaw(storage));
}

export async function recordPracticeAttempt(
  attempt,
  { isAuthenticated, getAccessTokenSilently, storage } = {}
) {
  if (isAuthenticated && getAccessTokenSilently) {
    return apiRequest(
      '/api/v1/progress/attempt',
      {
        method: 'POST',
        body: JSON.stringify(attempt),
        timeoutMs: 10000,
      },
      getAccessTokenSilently
    );
  }
  const record = readGuestRaw(storage);
  const events = Array.isArray(record.events) ? [...record.events] : [];
  const now = new Date().toISOString();
  events.push({
    phrase_id: attempt.phrase_id,
    phrase_label: attempt.phrase_label,
    outcome: attempt.outcome,
    predicted_phrase: attempt.predicted_phrase || null,
    is_review_preview: Boolean(attempt.is_review_preview),
    timestamp: now,
  });
  const next = {
    ...record,
    events: events.slice(-MAX_GUEST_EVENTS),
    updated_at: now,
  };
  writeGuestRaw(next, storage);
  return summarizeGuestRecord(next);
}

export async function setLessonCompletion(
  { phrase_id, completed },
  { isAuthenticated, getAccessTokenSilently, storage } = {}
) {
  if (isAuthenticated && getAccessTokenSilently) {
    return apiRequest(
      '/api/v1/progress/lesson',
      {
        method: 'POST',
        body: JSON.stringify({ phrase_id, completed }),
        timeoutMs: 10000,
      },
      getAccessTokenSilently
    );
  }
  const record = readGuestRaw(storage);
  const set = new Set(Array.isArray(record.completed_lessons) ? record.completed_lessons : []);
  if (completed) set.add(phrase_id);
  else set.delete(phrase_id);
  const next = {
    ...record,
    completed_lessons: Array.from(set).sort(),
    updated_at: new Date().toISOString(),
  };
  writeGuestRaw(next, storage);
  return summarizeGuestRecord(next);
}

export async function savePreferences(
  prefs,
  { isAuthenticated, getAccessTokenSilently, storage } = {}
) {
  const merged = { ...DEFAULT_PREFERENCES, ...(prefs || {}) };
  if (isAuthenticated && getAccessTokenSilently) {
    return apiRequest(
      '/api/v1/progress/preferences',
      {
        method: 'PUT',
        body: JSON.stringify(merged),
        timeoutMs: 10000,
      },
      getAccessTokenSilently
    );
  }
  const record = readGuestRaw(storage);
  const next = {
    ...record,
    preferences: merged,
    updated_at: new Date().toISOString(),
  };
  writeGuestRaw(next, storage);
  return summarizeGuestRecord(next);
}

export async function resetProgress({ isAuthenticated, getAccessTokenSilently, storage } = {}) {
  if (isAuthenticated && getAccessTokenSilently) {
    return apiRequest(
      '/api/v1/progress',
      {
        method: 'DELETE',
        timeoutMs: 10000,
      },
      getAccessTokenSilently
    );
  }
  const record = readGuestRaw(storage);
  const next = {
    events: [],
    completed_lessons: [],
    preferences: { ...DEFAULT_PREFERENCES, ...(record.preferences || {}) },
    updated_at: null,
  };
  writeGuestRaw(next, storage);
  return summarizeGuestRecord(next);
}

/**
 * Compare a Phase 4E model prediction against a selected target phrase.
 * Never invents hand-position corrections or percentage mastery scores.
 */
export function evaluatePracticeOutcome(targetPhrase, prediction) {
  if (!prediction || typeof prediction !== 'object') {
    return {
      outcome: 'error',
      title: 'Could not evaluate recording',
      message: 'No response was returned by the recognition service. Please try again.',
    };
  }
  const status = prediction.status;
  if (status === 'low_visibility' || status === 'insufficient_motion') {
    return {
      outcome: 'insufficient_motion',
      title: 'Please try again',
      message: 'Please try again with both hands visible, clear lighting, and deliberate movement.',
    };
  }
  if (status === 'uncertain' || status === 'unknown') {
    return {
      outcome: 'uncertain',
      title: 'Result uncertain',
      message:
        'The model could not reliably classify this recording into the supported pilot vocabulary. Try again steadily.',
    };
  }
  if (status === 'recognized') {
    const predictedLabel = (prediction.english_caption || '').trim();
    const targetId = targetPhrase?.phrase_id || '';
    const targetLabel = (targetPhrase?.meaning || targetPhrase?.phrase || '').trim();
    const isMatch =
      (targetId && prediction.phrase_id && targetId === prediction.phrase_id) ||
      (targetLabel && predictedLabel.toLowerCase() === targetLabel.toLowerCase());

    if (isMatch) {
      return {
        outcome: 'matched_target',
        title: 'Model matched target phrase',
        message:
          'The model predicted the selected phrase. This is a model-assisted signal and cannot guarantee signing accuracy.',
      };
    }
    return {
      outcome: 'different_prediction',
      title: 'Different phrase predicted',
      message: `The model predicted a different phrase: "${predictedLabel || 'unknown'}".`,
    };
  }
  return {
    outcome: 'error',
    title: 'Recognition unavailable',
    message: prediction.message || 'The recognition service could not process this recording.',
  };
}
