# Experimental Workflow for Real 3D ISL Motion Assets

**Scope:** Research & authoring workflow for converting human ISL recordings into reviewed 3D avatar animations.  
**Policy:** Draft motion assets (`review_status: "draft"`) must stay out of learner/guest playback (`review_status: "validated"` requires recorded ISL-fluent review). The supplied ISL-CSLRT corpus contains videos, frames, and text annotations—not ready-made 3D signing clips.

---

## 1. Source Capture & Timestamped Tracking
1. Record or select an uncontested, single-signer human reference video with clear lighting and unobstructed upper body, hands, wrists, and face.
2. Run timestamped 3D landmark extraction (hands, wrists, forearms, upper body pose, and facial landmarks) at fixed frame timestamps matching the source FPS.
3. Log and flag frames with:
   - **Self-occlusion or hand-over-hand contact** (e.g., overlapping fingers, chin/chest contact)
   - **Monocular depth ambiguity** along the camera Z-axis (depth flips in wrist/elbow flexion)
   - **Motion blur or low-visibility handshape frames**

## 2. Rig Retargeting & Constraint Preservation
1. Retarget motion trajectories strictly to the `REQUIRED_RIG_NODES` contract (`Hips`, `Spine`, `Head`, `Left/RightUpperArm`, `Left/RightForearm`, `Left/RightWrist`, and 30 finger joints `Thumb/Index/Middle/Ring/Little` 1–3) plus **facial morph targets** (required whenever `requires_facial_controls: true`).
2. **Avoid generic temporal smoothing or cross-clip blending (`transition_seconds: 0`)** that rounds out crisp finger configurations, wrist orientations, or non-manual facial markers.
3. Export self-contained glTF 2.0 `.glb` files (no external buffer/texture URIs) with named clips matching `backend/data/avatar_manifest.json` durations within `<= 0.025s`.

## 3. Manual Correction & ISL-Fluent Review
1. Inspect occlusion/depth-error segments in a 3D authoring tool and manually correct finger-joint collisions, contact points, and non-manual facial expressions (eyebrow raise, head tilt, mouthing/negation).
2. Add provenance (`creator`, `license`, `source`, `attribution`) and exact `english_phrases` + `meaning` to `backend/data/avatar_manifest.json` using `backend/data/avatar_phrase.draft.example.json` as a template, keeping `review_status: "draft"` until reviewed.
3. Promote to `review_status: "validated"` only after an ISL-fluent reviewer signs off and `review: { reviewer_role, reviewed_at, notes }` is recorded. Never fabricate reviews or substitute fingerspelling/test clips.

---

## 4. Planned Production Avatar Attribution
- **Model:** "Joe | Realistic Human 3D Model" (https://skfb.ly/oTNBE)
- **Creator:** Arjun P Krishna
- **License:** Creative Commons Attribution 4.0 (http://creativecommons.org/licenses/by/4.0/)
- **Status:** Attribution recorded; asset not yet bundled, rig-inspected, or retargeted in `frontend/public/assets/`. The active test viewer currently uses the separate `CC0-1.0` procedural rig (`avatar-test.glb`).
