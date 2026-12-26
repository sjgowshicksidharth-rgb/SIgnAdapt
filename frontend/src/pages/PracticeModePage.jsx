import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth0 } from '@auth0/auth0-react';
import { getLearningResources } from '../services/learningService';
import {
  createEmptyProgress,
  evaluatePracticeOutcome,
  loadProgress,
  recordPracticeAttempt,
  resetProgress,
} from '../services/progressService';
import { recognizeSign } from '../services/signService';

function pickRecorderMimeType() {
  if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') {
    return '';
  }
  const candidates = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm', 'video/mp4'];
  return candidates.find((type) => MediaRecorder.isTypeSupported(type)) || '';
}

export default function PracticeModePage() {
  const [searchParams] = useSearchParams();
  const initialPhraseParam = searchParams.get('phrase') || '';
  const { isAuthenticated, getAccessTokenSilently } = useAuth0();
  const tokenGetter = isAuthenticated ? getAccessTokenSilently : null;

  const [phrases, setPhrases] = useState([]);
  const [usingReviewPreview, setUsingReviewPreview] = useState(false);
  const [selectedPhraseId, setSelectedPhraseId] = useState(initialPhraseParam);
  const [progress, setProgress] = useState(createEmptyProgress(isAuthenticated ? 'authenticated' : 'guest'));
  const [loadError, setLoadError] = useState('');

  // Camera & upload state (no auto-activation)
  const [cameraActive, setCameraActive] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [cameraError, setCameraError] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [prediction, setPrediction] = useState(null);

  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const fileInputRef = useRef(null);
  const abortRef = useRef(null);

  const stopCamera = useCallback(() => {
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      try {
        recorderRef.current.onstop = null;
        recorderRef.current.stop();
      } catch {
        // Ignore stop errors
      }
    }
    recorderRef.current = null;
    chunksRef.current = [];
    setIsRecording(false);

    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraActive(false);
  }, []);

  useEffect(() => {
    return () => {
      if (abortRef.current) abortRef.current.abort();
      stopCamera();
    };
  }, [stopCamera]);

  const loadPracticeContext = useCallback(async () => {
    setLoadError('');
    try {
      const [resources, userProg] = await Promise.all([
        getLearningResources({ getAccessTokenSilently: tokenGetter }),
        loadProgress({ isAuthenticated, getAccessTokenSilently: tokenGetter }),
      ]);
      const reviewed = resources.reviewed_resources || [];
      const preview = resources.review_workflow_items || [];
      const list = reviewed.length > 0 ? reviewed : preview;
      setUsingReviewPreview(reviewed.length === 0 && preview.length > 0);
      setPhrases(list);
      setProgress(userProg || createEmptyProgress(isAuthenticated ? 'authenticated' : 'guest'));
      setSelectedPhraseId((prev) => {
        if (prev && list.some((p) => p.phrase_id === prev)) return prev;
        return list[0]?.phrase_id || '';
      });
    } catch (err) {
      setLoadError(err?.message || 'Could not load practice vocabulary from backend.');
    }
  }, [isAuthenticated, tokenGetter]);

  useEffect(() => {
    loadPracticeContext();
  }, [loadPracticeContext]);

  const targetPhrase = phrases.find((p) => p.phrase_id === selectedPhraseId) || phrases[0] || null;
  const reducedMotion = Boolean(progress.preferences?.reduced_motion);

  const evaluateUploadedBlob = useCallback(
    async (fileOrBlob, filename) => {
      if (!targetPhrase) return;
      if (abortRef.current) abortRef.current.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setBusy(true);
      setCameraError('');
      setFeedback(null);
      setPrediction(null);

      try {
        const result = await recognizeSign(fileOrBlob, {
          filename,
          targetLanguage: 'en',
          getAccessTokenSilently: tokenGetter,
          signal: controller.signal,
        });
        setPrediction(result);
        const evaluated = evaluatePracticeOutcome(targetPhrase, result);
        setFeedback(evaluated);

        if (evaluated.outcome !== 'error') {
          const updated = await recordPracticeAttempt(
            {
              phrase_id: targetPhrase.phrase_id,
              phrase_label: targetPhrase.meaning,
              outcome: evaluated.outcome,
              predicted_phrase: result.english_caption || null,
              is_review_preview: usingReviewPreview,
            },
            { isAuthenticated, getAccessTokenSilently: tokenGetter }
          );
          setProgress(updated);
        }
      } catch (err) {
        if (err?.code === 'aborted') return;
        setFeedback({
          outcome: 'error',
          title: 'Recognition unavailable',
          message: err?.message || 'Could not evaluate this recording. Ensure the backend recognition model is running.',
        });
      } finally {
        setBusy(false);
      }
    },
    [targetPhrase, tokenGetter, isAuthenticated, usingReviewPreview]
  );

  const handleStartRecording = async () => {
    setCameraError('');
    setFeedback(null);
    setPrediction(null);

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setCameraError('Camera API is unavailable in this browser. Upload a short video clip instead.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setCameraActive(true);

      const mimeType = pickRecorderMimeType();
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = () => {
        const blobType = recorder.mimeType || 'video/webm';
        const ext = blobType.includes('mp4') ? 'mp4' : 'webm';
        const blob = new Blob(chunksRef.current, { type: blobType });
        stopCamera();
        if (blob.size > 0) {
          evaluateUploadedBlob(blob, `practice-attempt.${ext}`);
        }
      };
      recorderRef.current = recorder;
      recorder.start();
      setIsRecording(true);
    } catch (err) {
      stopCamera();
      const msg =
        err?.name === 'NotAllowedError'
          ? 'Camera permission was denied. Enable camera access in your browser settings or upload a short video file.'
          : err?.name === 'NotFoundError'
          ? 'No camera device was detected. Connect a webcam or upload a short video file.'
          : err?.message || 'Unable to start camera recording.';
      setCameraError(msg);
    }
  };

  const handleStopAndCheck = () => {
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      recorderRef.current.stop();
    } else {
      stopCamera();
    }
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    if (file) {
      evaluateUploadedBlob(file, file.name);
    }
    e.target.value = '';
  };

  const handleResetProgress = async () => {
    try {
      const fresh = await resetProgress({ isAuthenticated, getAccessTokenSilently: tokenGetter });
      setProgress(fresh);
      setFeedback(null);
      setPrediction(null);
    } catch (err) {
      setCameraError(err?.message || 'Could not reset progress.');
    }
  };

  return (
    <div className={`flex flex-col w-full gap-space-lg max-w-7xl mx-auto ${reducedMotion ? 'motion-reduce' : ''}`}>
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-space-md pt-space-xs">
        <div>
          <h1 className="font-headline-lg text-headline-lg text-on-surface tracking-tight">Practice Mode</h1>
          <p className="font-body-md text-body-md text-outline">
            Record or upload a short sign clip for model-assisted comparison against the selected pilot phrase.
          </p>
        </div>

        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-surface-container text-label-sm font-semibold text-on-surface-variant self-start sm:self-auto">
          {isAuthenticated ? 'Signed-in Account Progress' : 'Guest Session Progress (Local)'}
        </span>
      </div>

      {usingReviewPreview && (
        <div className="rounded-xl bg-[#b45309]/10 border border-[#b45309]/25 px-4 py-2.5 text-body-sm text-[#b45309]">
          Note: No ISL-reviewed lessons are published yet. Phrases below are local pilot review examples (awaiting ISL review).
        </div>
      )}

      {loadError && (
        <div role="alert" className="rounded-xl bg-error/10 border border-error/30 px-4 py-3 text-body-sm text-error">
          {loadError}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-lg items-start">
        {/* Left: Target Phrase & Live Camera / Upload */}
        <div className="lg:col-span-7 bg-surface-container-lowest rounded-xl p-space-lg shadow-sm border border-surface-container-high/40 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <label htmlFor="targetPhraseSelect" className="font-headline-sm text-headline-sm font-semibold text-on-surface">
              Target Phrase
            </label>
            <select
              id="targetPhraseSelect"
              value={selectedPhraseId}
              onChange={(e) => {
                setSelectedPhraseId(e.target.value);
                setFeedback(null);
                setPrediction(null);
              }}
              disabled={!phrases.length}
              className="rounded-lg border border-surface-container-high bg-surface px-3 py-2 text-body-sm text-on-surface min-w-[240px]"
            >
              {phrases.length === 0 ? (
                <option value="">No supported phrases available</option>
              ) : (
                phrases.map((p) => (
                  <option key={p.phrase_id} value={p.phrase_id}>
                    {p.meaning}
                  </option>
                ))
              )}
            </select>
          </div>

          {/* Camera Preview Area */}
          <div className="relative w-full aspect-[16/10] rounded-xl bg-surface-container overflow-hidden flex items-center justify-center border border-surface-container-high/40">
            <video
              ref={videoRef}
              muted
              playsInline
              className={`w-full h-full object-cover ${cameraActive ? 'block' : 'hidden'}`}
              aria-label="Live local camera preview for practice recording"
            />
            {!cameraActive && (
              <div className="text-center p-6 space-y-2 max-w-md">
                <span className="material-symbols-outlined text-[44px] text-outline" aria-hidden="true">
                  videocam
                </span>
                <p className="font-headline-sm text-headline-sm font-semibold text-on-surface">
                  Camera starts only when you click Record
                </p>
                <p className="text-body-sm text-on-surface-variant">
                  Recordings are analyzed transiently and are never saved on the server.
                </p>
              </div>
            )}
            {isRecording && (
              <div className="absolute top-3 left-3 px-2.5 py-1 rounded-full bg-error text-white text-[12px] font-semibold">
                Recording…
              </div>
            )}
          </div>

          {cameraError && (
            <div role="alert" className="rounded-lg bg-error/10 border border-error/30 px-3.5 py-2.5 text-body-sm text-error">
              {cameraError}
            </div>
          )}

          {/* Controls */}
          <div className="flex flex-wrap items-center gap-3">
            {!isRecording ? (
              <button
                type="button"
                onClick={handleStartRecording}
                disabled={busy || !targetPhrase}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold shadow-sm hover:bg-primary-container disabled:opacity-50 transition-colors motion-reduce:transition-none focus:outline-none focus:ring-2 focus:ring-primary"
              >
                <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                  fiber_manual_record
                </span>
                <span>Start Recording</span>
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={handleStopAndCheck}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-error text-white font-label-md text-label-md font-semibold shadow-sm focus:outline-none focus:ring-2 focus:ring-error"
                >
                  <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                    stop
                  </span>
                  <span>Stop &amp; Compare</span>
                </button>
                <button
                  type="button"
                  onClick={stopCamera}
                  className="px-4 py-2 rounded-lg bg-surface-container-low text-on-surface text-label-md font-semibold hover:bg-surface-container"
                >
                  Cancel
                </button>
              </>
            )}

            <button
              type="button"
              disabled={busy || !targetPhrase || isRecording}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-surface-container-low border border-surface-container-high text-on-surface font-label-md text-label-md font-semibold hover:bg-surface-container disabled:opacity-50"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                upload_file
              </span>
              <span>Upload Video Clip</span>
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept="video/*"
              onChange={handleFileChange}
              className="sr-only"
              aria-label="Upload short sign language video clip for practice"
            />
          </div>
        </div>

        {/* Right: Neutral Model-Assisted Feedback + Real Totals */}
        <div className="lg:col-span-5 space-y-space-md">
          <div
            aria-live="polite"
            className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm border border-surface-container-high/40 space-y-3"
          >
            <h2 className="font-headline-sm text-headline-sm font-bold text-on-surface">
              Model-Assisted Comparison
            </h2>

            {busy ? (
              <p className="text-body-sm text-on-surface-variant">Analyzing clip with the pilot recognizer…</p>
            ) : feedback ? (
              <div className="space-y-2">
                <p
                  className={`font-headline-sm text-headline-sm font-bold ${
                    feedback.outcome === 'matched_target'
                      ? 'text-[#059669]'
                      : feedback.outcome === 'different_prediction'
                      ? 'text-[#b45309]'
                      : 'text-error'
                  }`}
                >
                  {feedback.title}
                </p>
                <p className="text-body-sm text-on-surface">{feedback.message}</p>
                {prediction?.raw_softmax_score !== undefined && prediction?.status === 'recognized' && (
                  <p className="text-[12px] text-outline">
                    Uncalibrated model score: {prediction.raw_softmax_score} (cannot establish signing accuracy).
                  </p>
                )}
              </div>
            ) : (
              <p className="text-body-sm text-on-surface-variant">
                Submit a short recording or video clip to compare the model prediction against &ldquo;
                {targetPhrase?.meaning || 'the selected phrase'}&rdquo;.
              </p>
            )}

            <div className="pt-3 border-t border-surface-container-high/40 text-[12px] text-outline">
              Limitation: Closed-set 10-phrase pilot model; out-of-vocabulary rejection is unvalidated. No hand-angle corrections or percentage mastery scores are fabricated.
            </div>
          </div>

          <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm border border-surface-container-high/40 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-headline-sm text-headline-sm font-bold text-on-surface">
                Recorded Progress
              </h2>
              <button
                type="button"
                onClick={handleResetProgress}
                className="text-label-sm font-semibold text-error hover:underline focus:outline-none focus:ring-2 focus:ring-error rounded px-1"
              >
                Reset Progress
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3 text-center">
              <div className="rounded-lg bg-surface-container-low p-3">
                <div className="text-headline-md font-bold text-on-surface">{progress.attempt_count}</div>
                <div className="text-label-sm text-on-surface-variant">Total Attempts</div>
              </div>
              <div className="rounded-lg bg-surface-container-low p-3">
                <div className="text-headline-md font-bold text-[#059669]">{progress.target_match_count}</div>
                <div className="text-label-sm text-on-surface-variant">Matched Target</div>
              </div>
              <div className="rounded-lg bg-surface-container-low p-3">
                <div className="text-headline-md font-bold text-[#b45309]">{progress.different_prediction_count}</div>
                <div className="text-label-sm text-on-surface-variant">Different Phrase</div>
              </div>
              <div className="rounded-lg bg-surface-container-low p-3">
                <div className="text-headline-md font-bold text-on-surface">{progress.completed_lesson_count}</div>
                <div className="text-label-sm text-on-surface-variant">Completed Lessons</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
