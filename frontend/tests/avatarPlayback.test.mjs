import test from 'node:test';
import assert from 'node:assert/strict';
import { clipAtTime, inspectRig, REQUIRED_RIG_NODES, totalDuration, validatePlan } from '../src/utils/avatarPlayback.js';

const testPlan = {
  id: 'motion-test',
  caption: 'Animation test — not ISL',
  avatar_url: '/assets/avatar-test.glb',
  clips: [
    { name: 'arm-check', duration_seconds: 3, transition_seconds: 0 },
    { name: 'finger-check', duration_seconds: 3, transition_seconds: 0 },
  ],
  review_status: 'animation_test',
  requires_facial_controls: false,
};

test('validatePlan accepts six-second test sequence and rejects mismatched duration or transitions', () => {
  validatePlan(testPlan, [
    { name: 'arm-check', duration: 3 },
    { name: 'finger-check', duration: 3 },
  ]);
  assert.equal(totalDuration(testPlan.clips), 6);

  assert.throws(
    () =>
      validatePlan(testPlan, [
        { name: 'arm-check', duration: 2.5 },
        { name: 'finger-check', duration: 3 },
      ]),
    /Duration mismatch/
  );

  assert.throws(
    () =>
      validatePlan(
        {
          ...testPlan,
          clips: [{ name: 'arm-check', duration_seconds: 3, transition_seconds: 0.25 }],
        },
        [{ name: 'arm-check', duration: 3 }]
      ),
    /Blended transitions are not enabled/
  );
});

test('clipAtTime sequences arm-check (0-3s) then finger-check (3-6s) and stops at 6s', () => {
  assert.deepEqual(clipAtTime(testPlan.clips, 0), { index: 0, name: 'arm-check', localTime: 0, complete: false });
  assert.deepEqual(clipAtTime(testPlan.clips, 1.5), { index: 0, name: 'arm-check', localTime: 1.5, complete: false });
  assert.deepEqual(clipAtTime(testPlan.clips, 3.0), { index: 1, name: 'finger-check', localTime: 0, complete: false });
  assert.deepEqual(clipAtTime(testPlan.clips, 6.0), { index: 1, name: 'finger-check', localTime: 3, complete: true });
});

test('inspectRig detects missing joints and absent facial morph controls', () => {
  const fullRig = inspectRig(REQUIRED_RIG_NODES, 0);
  assert.equal(fullRig.missing.length, 0);
  assert.equal(fullRig.fingerJointCount, 30);
  assert.equal(fullRig.facialControls, false);

  const partialRig = inspectRig(['Hips', 'Spine'], 2);
  assert.ok(partialRig.missing.includes('Head'));
  assert.equal(partialRig.facialControls, true);
});
