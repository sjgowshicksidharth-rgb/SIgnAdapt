import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { clipAtTime, inspectRig, totalDuration, validatePlan } from '../utils/avatarPlayback';

function disposeAsset(gltf) {
  if (!gltf?.scene) return;
  const geometries = new Set();
  const materials = new Set();
  const textures = new Set();
  gltf.scene.traverse((object) => {
    if (object.isMesh) {
      if (object.geometry) geometries.add(object.geometry);
      const list = Array.isArray(object.material) ? object.material : [object.material];
      list.forEach((material) => {
        if (!material) return;
        materials.add(material);
        Object.values(material).forEach((val) => {
          if (val && val.isTexture) textures.add(val);
        });
      });
    }
  });
  geometries.forEach((g) => g.dispose());
  materials.forEach((m) => m.dispose());
  textures.forEach((t) => t.dispose());
}

function frameAvatar(camera, sceneGroup, width, height) {
  if (!camera || !sceneGroup) return;
  const box = new THREE.Box3().setFromObject(sceneGroup);
  const dimensions = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const aspect = Math.max(width, 1) / Math.max(height, 1);
  const halfFov = THREE.MathUtils.degToRad(camera.fov / 2);
  // Neutral bound with extra width so raised arms, wrists, and fingers stay inside the frame.
  const safeWidth = Math.max(dimensions.x * 1.7, 1.65);
  const distance = Math.max(
    (dimensions.y * 1.1) / (2 * Math.tan(halfFov)),
    safeWidth / (2 * Math.tan(halfFov) * aspect)
  );
  camera.aspect = aspect;
  camera.position.set(center.x, center.y + 0.05, center.z + Math.max(distance, 3));
  camera.lookAt(center.x, center.y + 0.05, 0);
  camera.updateProjectionMatrix();
}

class ViewerErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { failed: false, message: '' };
  }
  static getDerivedStateFromError(error) {
    return { failed: true, message: error?.message || 'The 3D viewer could not start.' };
  }
  componentDidCatch(error) {
    this.props.onError?.(`3D viewer unavailable: ${error?.message || 'Unexpected error'}`);
  }
  render() {
    if (this.state.failed) {
      return (
        <div role="alert" className="p-6 text-center text-sm text-error">
          {this.state.message}
        </div>
      );
    }
    return this.props.children;
  }
}

function AvatarCanvas({
  plan,
  playing,
  speed,
  replayKey,
  onProgress,
  onEnded,
  onError,
  onRigInspected,
}) {
  const containerRef = useRef(null);
  const playingRef = useRef(playing);
  const speedRef = useRef(speed);
  const callbacksRef = useRef({ onProgress, onEnded, onError, onRigInspected });

  playingRef.current = playing;
  speedRef.current = speed;
  callbacksRef.current = { onProgress, onEnded, onError, onRigInspected };

  const runtimeRef = useRef({
    renderer: null,
    scene: null,
    camera: null,
    mixer: null,
    actions: new Map(),
    gltf: null,
    elapsed: 0,
    selected: -1,
    ended: false,
    lastReport: -1,
    duration: 0,
    poseFn: null,
  });

  const [status, setStatus] = useState('Loading 3D avatar and checking rig bindings…');
  const [error, setError] = useState(null);
  const [rigSummary, setRigSummary] = useState('');

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !plan) return undefined;

    let active = true;
    let rafId = 0;
    let resizeObserver = null;
    const controller = new AbortController();

    setError(null);
    setRigSummary('');
    setStatus('Loading 3D avatar and checking rig bindings…');

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      const msg = 'WebGL is unavailable. Enable hardware acceleration to view the 3D avatar.';
      setError(msg);
      callbacksRef.current.onError?.(msg);
      return undefined;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.shadowMap.enabled = true;
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    renderer.domElement.style.display = 'block';
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const handleContextLost = (event) => {
      event.preventDefault();
      const msg = 'WebGL context lost. Reload or replay to restore the 3D viewer.';
      setError(msg);
      callbacksRef.current.onError?.(msg);
    };
    const handleContextRestored = () => {
      setError(null);
    };
    renderer.domElement.addEventListener('webglcontextlost', handleContextLost);
    renderer.domElement.addEventListener('webglcontextrestored', handleContextRestored);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 30);

    const ambient = new THREE.AmbientLight(0xffffff, 1.5);
    const hemi = new THREE.HemisphereLight('#eaf7ff', '#546c6c', 1.8);
    const keyLight = new THREE.DirectionalLight(0xffffff, 2.2);
    keyLight.position.set(3, 5, 4);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.set(1024, 1024);
    const fillLight = new THREE.DirectionalLight('#c2e5ed', 1.0);
    fillLight.position.set(-3, 3, 1);
    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(10, 10),
      new THREE.ShadowMaterial({ opacity: 0.12 })
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = 0.02;
    floor.receiveShadow = true;
    scene.add(ambient, hemi, keyLight, fillLight, floor);

    const rt = runtimeRef.current;
    rt.renderer = renderer;
    rt.scene = scene;
    rt.camera = camera;
    rt.duration = totalDuration(plan.clips);

    async function loadAndStart() {
      try {
        const url = new URL(plan.avatar_url, window.location.origin);
        if (
          url.origin !== window.location.origin ||
          !url.pathname.startsWith('/assets/') ||
          !url.pathname.endsWith('.glb')
        ) {
          throw new Error('Avatar assets must be local GLB files under /assets/.');
        }
        const response = await fetch(url.toString(), { signal: controller.signal });
        if (!response.ok) {
          throw new Error(`Avatar asset could not be loaded (HTTP ${response.status}).`);
        }
        const bytes = await response.arrayBuffer();
        if (bytes.byteLength < 12 || new DataView(bytes).getUint32(0, true) !== 0x46546c67) {
          throw new Error('The avatar asset is not a valid GLB file.');
        }

        const loader = new GLTFLoader();
        const gltf = await loader.parseAsync(bytes, new URL('.', url).href);
        if (!active) {
          disposeAsset(gltf);
          return;
        }

        validatePlan(plan, gltf.animations);

        const nodeNames = [];
        let morphCount = 0;
        gltf.scene.traverse((obj) => {
          nodeNames.push(obj.name);
          if (obj.isMesh) {
            morphCount += obj.morphTargetInfluences?.length ?? 0;
            obj.castShadow = true;
            obj.receiveShadow = true;
          }
        });

        const rig = inspectRig(nodeNames, morphCount);
        if (rig.missing.length) {
          throw new Error(`Avatar rig is missing required joints: ${rig.missing.join(', ')}.`);
        }
        if (plan.requires_facial_controls === true && !rig.facialControls) {
          throw new Error('This sequence requires facial expression controls that are absent from the avatar.');
        }

        const summary = `${rig.fingerJointCount} finger joints · ${
          rig.facialControls ? 'Facial controls detected' : 'No facial expression controls'
        }`;
        setRigSummary(summary);
        callbacksRef.current.onRigInspected?.(rig);

        scene.add(gltf.scene);
        rt.gltf = gltf;

        const mixer = new THREE.AnimationMixer(gltf.scene);
        rt.mixer = mixer;
        rt.actions = new Map(gltf.animations.map((clip) => [clip.name, mixer.clipAction(clip)]));

        const pose = (elapsedSec) => {
          const current = clipAtTime(plan.clips, elapsedSec);
          if (current.index < 0) return null;
          const clipSpec = plan.clips[current.index];
          const action = rt.actions.get(clipSpec.name);
          if (!action) return null;
          if (current.index !== rt.selected) {
            mixer.stopAllAction();
            action.reset().setLoop(THREE.LoopOnce, 1).play();
            action.clampWhenFinished = true;
            // Explicit timeline owns time; no crossfade smoothing that distorts handshapes.
            action.paused = true;
            rt.selected = current.index;
          }
          action.time = current.localTime;
          mixer.update(0);
          return current.name;
        };
        rt.poseFn = pose;
        rt.elapsed = 0;
        rt.selected = -1;
        rt.ended = false;
        rt.lastReport = -1;

        const updateSize = () => {
          const rect = container.getBoundingClientRect();
          const w = Math.max(Math.floor(rect.width), 100);
          const h = Math.max(Math.floor(rect.height), 100);
          renderer.setSize(w, h, false);
          frameAvatar(camera, gltf.scene, w, h);
        };
        updateSize();

        if (typeof ResizeObserver !== 'undefined') {
          resizeObserver = new ResizeObserver(updateSize);
          resizeObserver.observe(container);
        }

        const firstClip = pose(0);
        setStatus('');
        callbacksRef.current.onProgress?.(0, rt.duration, firstClip);

        let lastTs = performance.now();
        const tick = (now) => {
          if (!active) return;
          const dt = Math.min((now - lastTs) / 1000, 0.1);
          lastTs = now;

          if (playingRef.current && !rt.ended) {
            const clampedSpeed = Number.isFinite(speedRef.current)
              ? THREE.MathUtils.clamp(speedRef.current, 0.25, 2)
              : 1;
            rt.elapsed = Math.min(rt.duration, rt.elapsed + dt * clampedSpeed);
            const activeName = pose(rt.elapsed);
            if (rt.elapsed - rt.lastReport >= 0.08 || rt.elapsed >= rt.duration) {
              callbacksRef.current.onProgress?.(rt.elapsed, rt.duration, activeName);
              rt.lastReport = rt.elapsed;
            }
            if (rt.elapsed >= rt.duration) {
              rt.ended = true;
              callbacksRef.current.onEnded?.();
            }
          }
          renderer.render(scene, camera);
          rafId = requestAnimationFrame(tick);
        };
        renderer.render(scene, camera);
        rafId = requestAnimationFrame(tick);
      } catch (caught) {
        if (!active || controller.signal.aborted) return;
        const msg = caught instanceof Error ? caught.message : 'The 3D avatar could not be loaded.';
        setError(msg);
        callbacksRef.current.onError?.(msg);
      }
    }

    loadAndStart();

    return () => {
      active = false;
      controller.abort();
      if (rafId) cancelAnimationFrame(rafId);
      if (resizeObserver) resizeObserver.disconnect();
      renderer.domElement.removeEventListener('webglcontextlost', handleContextLost);
      renderer.domElement.removeEventListener('webglcontextrestored', handleContextRestored);
      if (rt.mixer && rt.gltf?.scene) {
        rt.mixer.stopAllAction();
        rt.mixer.uncacheRoot(rt.gltf.scene);
      }
      if (rt.gltf) disposeAsset(rt.gltf);
      floor.geometry.dispose();
      floor.material.dispose();
      renderer.dispose();
      rt.mixer = null;
      rt.gltf = null;
      rt.poseFn = null;
    };
  }, [plan]);

  // Explicit Replay / Stop reset without reloading the GLB asset
  useEffect(() => {
    const rt = runtimeRef.current;
    if (!rt.poseFn || !rt.renderer || !rt.scene || !rt.camera) return;
    rt.elapsed = 0;
    rt.selected = -1;
    rt.ended = false;
    rt.lastReport = -1;
    const firstClip = rt.poseFn(0);
    rt.renderer.render(rt.scene, rt.camera);
    callbacksRef.current.onProgress?.(0, rt.duration, firstClip);
  }, [replayKey]);

  return (
    <div className="relative w-full h-full min-h-[260px]">
      <div ref={containerRef} className="w-full h-full min-h-[260px]" />
      {rigSummary && !error && (
        <div className="absolute top-2 right-3 text-[11px] font-medium text-on-surface-variant bg-surface-container-lowest/85 px-2.5 py-1 rounded-full pointer-events-none">
          {rigSummary}
        </div>
      )}
      {(error || status) && (
        <div
          role={error ? 'alert' : 'status'}
          className={`absolute inset-0 flex items-center justify-center p-6 text-center text-sm bg-surface-container/90 ${
            error ? 'text-error font-medium' : 'text-on-surface-variant'
          }`}
        >
          {error || status}
        </div>
      )}
    </div>
  );
}

export default function AvatarViewer(props) {
  if (!props.plan) {
    return null;
  }
  return (
    <ViewerErrorBoundary key={props.plan.id} onError={props.onError}>
      <AvatarCanvas {...props} />
    </ViewerErrorBoundary>
  );
}
