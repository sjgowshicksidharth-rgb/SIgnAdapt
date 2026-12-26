import test from 'node:test';
import assert from 'node:assert/strict';
import {
  clearGuestProgress,
  evaluatePracticeOutcome,
  loadProgress,
  recordPracticeAttempt,
  resetProgress,
  savePreferences,
  setLessonCompletion,
} from '../src/services/progressService.js';

function createMemoryStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

test('evaluatePracticeOutcome returns neutral evidence-based messages without invented corrections', () => {
  const target = { phrase_id: 'phr_help', meaning: 'help me' };

  const match = evaluatePracticeOutcome(target, { status: 'recognized', phrase_id: 'phr_help', english_caption: 'help me' });
  assert.equal(match.outcome, 'matched_target');
  assert.match(match.message, /cannot guarantee signing accuracy/i);

  const diff = evaluatePracticeOutcome(target, { status: 'recognized', phrase_id: 'phr_who', english_caption: 'who are you' });
  assert.equal(diff.outcome, 'different_prediction');
  assert.match(diff.message, /different phrase/i);

  const lowVis = evaluatePracticeOutcome(target, { status: 'low_visibility' });
  assert.equal(lowVis.outcome, 'insufficient_motion');
  assert.match(lowVis.message, /both hands visible/i);

  const uncertain = evaluatePracticeOutcome(target, { status: 'uncertain' });
  assert.equal(uncertain.outcome, 'uncertain');
});

test('guest progress tracks repeat attempts, completions, preferences, and clears cleanly', async () => {
  const storage = createMemoryStorage();

  let prog = await loadProgress({ isAuthenticated: false, storage });
  assert.equal(prog.user_scope, 'guest');
  assert.equal(prog.attempt_count, 0);

  prog = await recordPracticeAttempt(
    { phrase_id: 'phr_help', phrase_label: 'help me', outcome: 'matched_target', is_review_preview: false },
    { isAuthenticated: false, storage }
  );
  prog = await recordPracticeAttempt(
    { phrase_id: 'phr_help', phrase_label: 'help me', outcome: 'different_prediction', predicted_phrase: 'who are you', is_review_preview: false },
    { isAuthenticated: false, storage }
  );
  prog = await setLessonCompletion({ phrase_id: 'phr_help', completed: true }, { isAuthenticated: false, storage });
  prog = await savePreferences({ prefer_avatar: true, reduced_motion: true }, { isAuthenticated: false, storage });

  assert.equal(prog.attempt_count, 2);
  assert.equal(prog.target_match_count, 1);
  assert.equal(prog.different_prediction_count, 1);
  assert.equal(prog.completed_lesson_count, 1);
  assert.equal(prog.preferences.prefer_avatar, true);
  assert.equal(prog.preferences.reduced_motion, true);

  const afterReset = await resetProgress({ isAuthenticated: false, storage });
  assert.equal(afterReset.attempt_count, 0);
  assert.equal(afterReset.completed_lesson_count, 0);
  assert.equal(afterReset.preferences.prefer_avatar, true);

  const afterClear = clearGuestProgress(storage);
  assert.equal(afterClear.attempt_count, 0);
  assert.equal(afterClear.preferences.prefer_avatar, false);
});
