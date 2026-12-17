export const REQUIRED_RIG_NODES = [
  'Hips',
  'Spine',
  'Head',
  ...['Left', 'Right'].flatMap((side) => [
    `${side}UpperArm`,
    `${side}Forearm`,
    `${side}Wrist`,
    ...['Thumb', 'Index', 'Middle', 'Ring', 'Little'].flatMap((finger) =>
      [1, 2, 3].map((segment) => `${side}${finger}${segment}`)
    ),
  ]),
];

export function totalDuration(clips) {
  return (clips || []).reduce((total, clip) => total + (Number(clip.duration_seconds) || 0), 0);
}

/**
 * Validates a sequence playback plan against actual GLB clip metadata.
 * Rejects unreviewed phrases, missing clips, blended transitions, and duration mismatches.
 */
export function validatePlan(plan, clips) {
  if (!plan || !['animation_test', 'validated'].includes(plan.review_status)) {
    throw new Error('This sequence has not been approved for playback.');
  }
  if (!Array.isArray(plan.clips) || !plan.clips.length) {
    throw new Error('The animation sequence is empty.');
  }
  if (plan.clips.length > 200) {
    throw new Error('The animation sequence is too long.');
  }

  const available = new Map((clips || []).map((clip) => [clip.name, clip.duration]));
  for (const clip of plan.clips) {
    if (!Number.isFinite(clip.duration_seconds) || clip.duration_seconds <= 0) {
      throw new Error(`Invalid duration for ${clip.name}.`);
    }
    if (clip.transition_seconds !== 0) {
      throw new Error(
        'Blended transitions are not enabled. Supply reviewed clips with explicit transition motion.'
      );
    }
    const duration = available.get(clip.name);
    if (duration === undefined) {
      throw new Error(`Animation clip "${clip.name}" is missing from the avatar asset.`);
    }
    if (Math.abs(duration - clip.duration_seconds) > 0.025) {
      throw new Error(
        `Duration mismatch for "${clip.name}". Expected ${clip.duration_seconds}s, found ${Number(duration).toFixed(2)}s.`
      );
    }
  }
}

/**
 * Single explicit timeline owner so long frames or speed changes cannot skip elapsed clips.
 */
export function clipAtTime(clips, elapsed) {
  if (!Array.isArray(clips) || !clips.length) {
    return { index: -1, name: null, localTime: 0, complete: true };
  }
  let start = 0;
  const total = totalDuration(clips);
  const safeElapsed = Math.min(Math.max(elapsed, 0), total);
  for (let index = 0; index < clips.length; index++) {
    const clip = clips[index];
    if (safeElapsed < start + clip.duration_seconds || index === clips.length - 1) {
      return {
        index,
        name: clip.name,
        localTime: Math.min(safeElapsed - start, clip.duration_seconds),
        complete: safeElapsed >= total,
      };
    }
    start += clip.duration_seconds;
  }
  return { index: -1, name: null, localTime: 0, complete: true };
}

export function inspectRig(nodeNames, morphCount) {
  const names = new Set(nodeNames || []);
  const fingerJointCount = REQUIRED_RIG_NODES.filter((name) =>
    /(?:Thumb|Index|Middle|Ring|Little)\d$/.test(name)
  ).filter((name) => names.has(name)).length;

  return {
    missing: REQUIRED_RIG_NODES.filter((name) => !names.has(name)),
    facialControls: Number(morphCount) > 0,
    fingerJointCount,
  };
}
