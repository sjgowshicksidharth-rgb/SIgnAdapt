import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth0 } from '@auth0/auth0-react';
import SampleDataBadge from '../components/ui/SampleDataBadge';
import AvatarViewer from '../components/AvatarViewer';
import { API_BASE_URL } from '../services/api';
import { getModelsStatus, getPilotPhrases, processText } from '../services/textService';
import { recognizeSign } from '../services/signService';
import { synthesizeSpeech, transcribeVoice } from '../services/voiceService';
import { getAvatarPhrasePlan, getAvatarTestPlan } from '../services/avatarService';
import { encodeWavBlob, mergeFloat32Chunks } from '../utils/audioWavRecorder';

const FALLBACK_LANGUAGES = [
  { code: 'en', name: 'English', native_label: 'English', speech_locale: 'en-IN' },
  { code: 'ta', name: 'Tamil', native_label: 'தமிழ்', speech_locale: 'ta-IN' },
  { code: 'te', name: 'Telugu', native_label: 'తెలుగు', speech_locale: 'te-IN' },
  { code: 'kn', name: 'Kannada', native_label: 'ಕನ್ನಡ', speech_locale: 'kn-IN' },
  { code: 'ml', name: 'Malayalam', native_label: 'മലയാളം', speech_locale: 'ml-IN' },
  { code: 'hi', name: 'Hindi', native_label: 'हिन्दी', speech_locale: 'hi-IN' },
];

function formatSeconds(sec) {
  if (!Number.isFinite(sec) || sec < 0) return '00:00';
  const total = Math.floor(sec);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function pickSupportedRecorderMimeType() {
  if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') {
    return '';
  }
  const candidates = [
    'video/webm;codecs=vp9',
    'video/webm;codecs=vp8',
    'video/webm',
    'video/mp4',
  ];
  return candidates.find((mime) => MediaRecorder.isTypeSupported(mime)) || '';
}

export default function TranslationHubPage() {
  const [searchParams] = useSearchParams();
  const initialMode = searchParams.get('mode') || 'text-to-speech';
  const { isAuthenticated, getAccessTokenSilently } = useAuth0();

  const [mode, setMode] = useState(initialMode); // 'sign-to-text' | 'speech-to-text' | 'text-to-speech' | 'text-to-sign'
  const [outputTab, setOutputTab] = useState('text'); // 'text' | 'speech'
  const [inputText, setInputText] = useState('');
  const [outputText, setOutputText] = useState('');
  const [outputMeta, setOutputMeta] = useState(null);
  const [warnings, setWarnings] = useState([]);
  const [errorMessage, setErrorMessage] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [speechSpeaking, setSpeechSpeaking] = useState(false);

  // Phase 4B reference-video player state
  const [pilotPhrases, setPilotPhrases] = useState([]);
  const [referenceMedia, setReferenceMedia] = useState(null);
  const [isVideoPlaying, setIsVideoPlaying] = useState(false);
  const [videoTime, setVideoTime] = useState(0);
  const [videoDuration, setVideoDuration] = useState(0);
  const [playbackSpeed, setPlaybackSpeed] = useState(1.0);

  // Phase 5A multilingual text & confirmation state
  const [sourceLanguage, setSourceLanguage] = useState('en');
  const [targetLanguage, setTargetLanguage] = useState('en');
  const [confirmationPrompt, setConfirmationPrompt] = useState(null);

  // Phase 4E camera capture & model prediction state
  const [cameraActive, setCameraActive] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [cameraStatusText, setCameraStatusText] = useState('');
  const [signPrediction, setSignPrediction] = useState(null);

  const [statusState, setStatusState] = useState({
    loading: true,
    online: false,
    models: null,
    error: '',
  });

  // Phase 5B voice & speech synthesis state
  const [isMicRecording, setIsMicRecording] = useState(false);
  const [micStatusText, setMicStatusText] = useState('');
  const [voiceResult, setVoiceResult] = useState(null);
  const [editableTranscript, setEditableTranscript] = useState('');
  const [browserVoices, setBrowserVoices] = useState([]);
  const [lastSpoken, setLastSpoken] = useState({ text: '', lang: 'en' });

  // Phase 6A 3D Avatar state (kept separate from human reference video & test animation)
  const [visualMode, setVisualMode] = useState('video'); // 'video' | 'avatar'
  const [avatarPlan, setAvatarPlan] = useState(null);
  const [avatarPlaying, setAvatarPlaying] = useState(false);
  const [avatarSpeed, setAvatarSpeed] = useState(1);
  const [avatarReplayKey, setAvatarReplayKey] = useState(0);
  const [avatarProgress, setAvatarProgress] = useState({ seconds: 0, total: 0, clipName: null });
  const [avatarError, setAvatarError] = useState('');
  const [avatarNotice, setAvatarNotice] = useState(null);

  const fileInputRef = useRef(null);
  const audioInputRef = useRef(null);
  const videoRef = useRef(null);
  const cameraVideoRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const recordedChunksRef = useRef([]);
  const micStreamRef = useRef(null);
  const audioCtxRef = useRef(null);
  const audioProcRef = useRef(null);
  const audioChunksRef = useRef([]);
  const serverAudioRef = useRef(null);
  const activeControllerRef = useRef(null);
  const requestSeqRef = useRef(0);

  const tokenGetter = isAuthenticated ? getAccessTokenSilently : null;

  const clearReferenceMedia = useCallback(() => {
    if (videoRef.current) {
      videoRef.current.pause();
    }
    setReferenceMedia(null);
    setIsVideoPlaying(false);
    setVideoTime(0);
    setVideoDuration(0);
    setAvatarError('');
    setAvatarNotice(null);
  }, []);

  const loadAvatarTestSequence = useCallback(async () => {
    setVisualMode('avatar');
    setAvatarError('');
    setAvatarNotice(null);
    try {
      const plan = await getAvatarTestPlan({ getAccessTokenSilently: tokenGetter });
      setAvatarPlan(plan);
      setAvatarPlaying(true);
      setAvatarReplayKey((k) => k + 1);
      setAvatarProgress({ seconds: 0, total: 6, clipName: plan?.clips?.[0]?.name || 'arm-check' });
    } catch (err) {
      setAvatarPlan(null);
      setAvatarPlaying(false);
      setAvatarError(err?.message || 'Unable to load the 3D animation test sequence.');
    }
  }, [tokenGetter]);

  const requestAvatarForActivePhrase = useCallback(
    async (textValue, langCode = 'en', phraseId = null) => {
      setVisualMode('avatar');
      setAvatarError('');
      setAvatarNotice(null);
      const clean = (textValue || '').trim();
      if (!clean) {
        setAvatarPlan(null);
        setAvatarPlaying(false);
        return;
      }
      try {
        const plan = await getAvatarPhrasePlan(
          { text: clean, language: langCode, phraseId },
          { getAccessTokenSilently: tokenGetter }
        );
        setAvatarPlan(plan);
        setAvatarPlaying(true);
        setAvatarReplayKey((k) => k + 1);
      } catch (err) {
        setAvatarPlan(null);
        setAvatarPlaying(false);
        setAvatarNotice({
          message:
            err?.message ||
            'No linguistically reviewed 3D ISL animation exists for this phrase yet.',
          hasReferenceVideo: Boolean(referenceMedia),
        });
      }
    },
    [tokenGetter, referenceMedia]
  );

  const stopCameraAndRecorder = useCallback(() => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      try {
        mediaRecorderRef.current.onstop = null;
        mediaRecorderRef.current.stop();
      } catch {
        // Ignore stop errors during cleanup
      }
    }
    mediaRecorderRef.current = null;
    recordedChunksRef.current = [];
    setIsRecording(false);

    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((track) => track.stop());
      mediaStreamRef.current = null;
    }
    if (cameraVideoRef.current) {
      cameraVideoRef.current.srcObject = null;
    }
    setCameraActive(false);
  }, []);

  const stopMicCapture = useCallback(() => {
    if (audioProcRef.current) {
      try {
        audioProcRef.current.disconnect();
        audioProcRef.current.onaudioprocess = null;
      } catch {
        // Ignore cleanup errors
      }
      audioProcRef.current = null;
    }
    if (audioCtxRef.current) {
      try {
        audioCtxRef.current.close();
      } catch {
        // Ignore cleanup errors
      }
      audioCtxRef.current = null;
    }
    if (micStreamRef.current) {
      micStreamRef.current.getTracks().forEach((track) => track.stop());
      micStreamRef.current = null;
    }
    audioChunksRef.current = [];
    setIsMicRecording(false);
  }, []);

  const stopSpeechPlayback = useCallback(() => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    if (serverAudioRef.current) {
      serverAudioRef.current.pause();
      serverAudioRef.current = null;
    }
    setSpeechSpeaking(false);
  }, []);

  const cancelInFlightRequest = useCallback(() => {
    requestSeqRef.current += 1;
    if (activeControllerRef.current) {
      activeControllerRef.current.abort();
      activeControllerRef.current = null;
    }
    setIsSubmitting(false);
  }, []);

  // Sync URL query param mode
  useEffect(() => {
    const qMode = searchParams.get('mode');
    if (qMode) {
      setMode(qMode);
    }
  }, [searchParams]);

  // Cancel active requests, release camera, and clear stale media when switching modes or unmounting
  useEffect(() => {
    cancelInFlightRequest();
    clearReferenceMedia();
    stopCameraAndRecorder();
    stopMicCapture();
    stopSpeechPlayback();
    setSignPrediction(null);
    setVoiceResult(null);
    setEditableTranscript('');
    setMicStatusText('');
    setConfirmationPrompt(null);
    setCameraStatusText('');
    setErrorMessage('');
    setWarnings([]);
    return () => {
      cancelInFlightRequest();
      stopCameraAndRecorder();
      stopMicCapture();
      stopSpeechPlayback();
    };
  }, [mode, cancelInFlightRequest, clearReferenceMedia, stopCameraAndRecorder, stopMicCapture, stopSpeechPlayback]);

  // Detect browser speechSynthesis voices at runtime
  useEffect(() => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
      return undefined;
    }
    const refreshVoices = () => {
      const list = window.speechSynthesis.getVoices() || [];
      setBrowserVoices(list);
    };
    refreshVoices();
    window.speechSynthesis.addEventListener?.('voiceschanged', refreshVoices);
    return () => {
      window.speechSynthesis.removeEventListener?.('voiceschanged', refreshVoices);
    };
  }, []);

  // Attach active MediaStream to preview video element once mounted
  useEffect(() => {
    if (cameraActive && cameraVideoRef.current && mediaStreamRef.current) {
      cameraVideoRef.current.srcObject = mediaStreamRef.current;
    }
  }, [cameraActive]);

  // Fetch truthful backend service & model readiness + pilot phrases on mount
  const loadBackendStatus = useCallback(async () => {
    const controller = new AbortController();
    setStatusState((prev) => ({ ...prev, loading: true, error: '' }));
    try {
      const [models, phrasesRes] = await Promise.all([
        getModelsStatus({ signal: controller.signal, timeoutMs: 5000 }),
        getPilotPhrases({ signal: controller.signal, timeoutMs: 5000 }).catch(() => ({ phrases: [] })),
      ]);
      setStatusState({
        loading: false,
        online: true,
        models,
        error: '',
      });
      setPilotPhrases(phrasesRes?.phrases || []);
    } catch (err) {
      if (err.isCancelled) return;
      setStatusState({
        loading: false,
        online: false,
        models: null,
        error: err.message || 'Backend offline',
      });
    }
  }, []);

  useEffect(() => {
    loadBackendStatus();
  }, [loadBackendStatus]);

  // Apply playback speed when reference video element or speed changes
  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.playbackRate = playbackSpeed;
    }
  }, [playbackSpeed, referenceMedia]);

  const findMatchingBrowserVoice = useCallback(
    (langCode) => {
      if (!browserVoices.length) return null;
      const base = (langCode || 'en').toLowerCase().split('-')[0];
      return (
        browserVoices.find((v) => v.lang?.toLowerCase().startsWith(`${base}-in`)) ||
        browserVoices.find((v) => v.lang?.toLowerCase() === base || v.lang?.toLowerCase().startsWith(`${base}-`)) ||
        null
      );
    },
    [browserVoices]
  );

  // Speech Output: server TTS adapter if configured, else matching browser voice (never speak regional text with English-only voice)
  const speakText = useCallback(
    async (textValue, langCode = 'en') => {
      const textToSpeak = (textValue || '').trim();
      if (!textToSpeak) {
        setErrorMessage('Enter or process text before using speech synthesis.');
        return;
      }

      stopSpeechPlayback();
      setLastSpoken({ text: textToSpeak, lang: langCode });

      const serverTtsAvailable = Boolean(statusState.models?.tts_details?.server_available);
      if (serverTtsAvailable) {
        try {
          const wavBlob = await synthesizeSpeech(
            { text: textToSpeak, language: langCode },
            { getAccessTokenSilently: tokenGetter }
          );
          const audioUrl = URL.createObjectURL(wavBlob);
          const audio = new Audio(audioUrl);
          serverAudioRef.current = audio;
          audio.onplay = () => setSpeechSpeaking(true);
          audio.onended = () => {
            setSpeechSpeaking(false);
            URL.revokeObjectURL(audioUrl);
          };
          audio.onerror = () => {
            setSpeechSpeaking(false);
            URL.revokeObjectURL(audioUrl);
          };
          await audio.play();
          return;
        } catch (err) {
          setErrorMessage(err.message || 'Server TTS failed.');
          return;
        }
      }

      if (!('speechSynthesis' in window)) {
        setErrorMessage('Browser speechSynthesis is unsupported and server TTS is unavailable.');
        return;
      }

      const matchedVoice = findMatchingBrowserVoice(langCode);
      const baseLang = (langCode || 'en').toLowerCase().split('-')[0];
      if (!matchedVoice && baseLang !== 'en') {
        setErrorMessage(
          `No matching browser voice installed for "${langCode}" and server TTS is unavailable. ` +
            'Regional text is not spoken with an English-only voice.'
        );
        return;
      }

      const langObj = (statusState.models?.supported_languages || FALLBACK_LANGUAGES).find(
        (l) => l.code === langCode
      );
      const utterance = new SpeechSynthesisUtterance(textToSpeak);
      utterance.lang = matchedVoice?.lang || langObj?.speech_locale || 'en-IN';
      if (matchedVoice) {
        utterance.voice = matchedVoice;
      }
      utterance.onstart = () => setSpeechSpeaking(true);
      utterance.onend = () => setSpeechSpeaking(false);
      utterance.onerror = () => setSpeechSpeaking(false);
      window.speechSynthesis.speak(utterance);
    },
    [statusState.models, stopSpeechPlayback, findMatchingBrowserVoice, tokenGetter]
  );

  const submitSignMedia = useCallback(
    async (fileOrBlob, filename) => {
      cancelInFlightRequest();
      clearReferenceMedia();
      const seq = requestSeqRef.current;
      const controller = new AbortController();
      activeControllerRef.current = controller;

      setIsSubmitting(true);
      setSignPrediction(null);
      setErrorMessage('');
      setWarnings([]);

      try {
        const result = await recognizeSign(fileOrBlob, {
          filename,
          targetLanguage,
          signal: controller.signal,
          getAccessTokenSilently: tokenGetter,
        });

        if (seq !== requestSeqRef.current) return;

        setSignPrediction(result);
        if (result.status === 'recognized' && result.english_caption) {
          // Only promote supported recognized predictions to text output; never auto-speak/avatar uncertain results
          setOutputText(result.localized_caption || result.english_caption);
          setOutputMeta({
            authMode: result.auth_mode,
            requestedAction: 'sign-to-text',
            requestId: result.request_id,
          });
        } else {
          setOutputText('');
          setOutputMeta(null);
        }
      } catch (err) {
        if (seq !== requestSeqRef.current || err.isCancelled) return;
        setSignPrediction(null);
        setOutputText('');
        setOutputMeta(null);
        setErrorMessage(err.message || 'Sign recognition request failed.');
      } finally {
        if (seq === requestSeqRef.current) {
          activeControllerRef.current = null;
          setIsSubmitting(false);
        }
      }
    },
    [cancelInFlightRequest, clearReferenceMedia, targetLanguage, tokenGetter]
  );

  const handleStartCamera = async () => {
    setErrorMessage('');
    setCameraStatusText('');
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') {
      setErrorMessage('Camera capture (getUserMedia) is not supported in this browser.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false,
      });
      mediaStreamRef.current = stream;
      setCameraActive(true);
      setCameraStatusText('Camera ready. Click "Start Recording" when ready to sign.');
    } catch (err) {
      stopCameraAndRecorder();
      if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
        setErrorMessage('Camera permission denied. Allow camera access or upload a recorded video instead.');
      } else if (err?.name === 'NotFoundError' || err?.name === 'DevicesNotFoundError') {
        setErrorMessage('No camera device found. Connect a camera or upload a video file.');
      } else {
        setErrorMessage(err?.message || 'Unable to access camera.');
      }
    }
  };

  const handleStartRecording = () => {
    if (!mediaStreamRef.current || typeof MediaRecorder === 'undefined') {
      setErrorMessage('MediaRecorder is unavailable in this browser. Use video upload instead.');
      return;
    }
    setErrorMessage('');
    setSignPrediction(null);
    recordedChunksRef.current = [];

    const mimeType = pickSupportedRecorderMimeType();
    try {
      const recorder = mimeType
        ? new MediaRecorder(mediaStreamRef.current, { mimeType })
        : new MediaRecorder(mediaStreamRef.current);
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          recordedChunksRef.current.push(event.data);
        }
      };

      recorder.onstop = () => {
        const chunks = recordedChunksRef.current;
        recordedChunksRef.current = [];
        setIsRecording(false);
        if (!chunks.length) {
          setErrorMessage('No video frames were captured. Please record again.');
          return;
        }
        const resolvedMime = recorder.mimeType || mimeType || 'video/webm';
        const ext = resolvedMime.includes('mp4') ? 'mp4' : 'webm';
        const blob = new Blob(chunks, { type: resolvedMime });
        submitSignMedia(blob, `camera-capture.${ext}`);
      };

      recorder.start(250);
      setIsRecording(true);
      setCameraStatusText('Recording sign... Click "Stop & Recognize" when finished.');
    } catch (err) {
      setIsRecording(false);
      setErrorMessage(err?.message || 'Failed to start MediaRecorder.');
    }
  };

  const handleStopAndRecognize = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      setCameraStatusText('Uploading recording for model prediction...');
      mediaRecorderRef.current.stop();
    }
  };

  const handleTextSubmit = async (
    overrideText = null,
    confirmedEnglish = null,
    overrideAction = null
  ) => {
    const textToSend = typeof overrideText === 'string' ? overrideText : inputText;
    const actionToRun = overrideAction || (mode === 'text-to-sign' ? 'text-to-sign' : 'text-to-speech');
    cancelInFlightRequest();
    clearReferenceMedia();

    const seq = requestSeqRef.current;
    const controller = new AbortController();
    activeControllerRef.current = controller;

    setIsSubmitting(true);
    setConfirmationPrompt(null);
    setErrorMessage('');
    setWarnings([]);
    setOutputText('');
    setOutputMeta(null);

    try {
      const result = await processText(
        {
          text: textToSend,
          sourceLanguage,
          targetLanguage: actionToRun === 'text-to-sign' ? 'en' : targetLanguage,
          requestedAction: actionToRun,
          confirmedEnglish,
        },
        {
          signal: controller.signal,
          getAccessTokenSilently: tokenGetter,
        }
      );

      if (seq !== requestSeqRef.current) return;

      const displayOut =
        actionToRun === 'text-to-speech' && result.translated_output
          ? result.translated_output
          : result.english_intermediate || result.processed_text;
      setOutputText(displayOut);
      setOutputMeta({
        authMode: result.auth_mode,
        requestedAction: result.requested_action,
        requestId: result.request_id,
        matchType: result.match_type,
        translationSource: result.translation_source,
        reviewStatus: result.review_status,
      });
      setWarnings(result.warnings || []);

      if (actionToRun === 'text-to-sign' && result.confirmation_required && result.english_intermediate) {
        setConfirmationPrompt({
          originalText: result.original_text,
          englishIntermediate: result.english_intermediate,
          translationSource: result.translation_source,
          reviewStatus: result.review_status,
        });
      }

      if (actionToRun === 'text-to-sign' && result.matched_phrase && result.media_url) {
        setReferenceMedia({
          phraseId: result.phrase_id,
          clipId: result.clip_id,
          caption: result.caption || result.processed_text,
          gloss: result.gloss,
          sourceType: result.source_type,
          reviewState: result.review_state,
          reviewLabel: result.review_label || 'Dataset example · awaiting ISL review',
          mediaUrl: result.media_url,
        });
      }

      if (actionToRun === 'text-to-speech' && displayOut) {
        speakText(displayOut, targetLanguage);
      }
    } catch (err) {
      if (seq !== requestSeqRef.current || err.isCancelled) return;
      clearReferenceMedia();
      setOutputText('');
      setOutputMeta(null);
      setErrorMessage(err.message || 'Failed to process text input.');
    } finally {
      if (seq === requestSeqRef.current) {
        activeControllerRef.current = null;
        setIsSubmitting(false);
      }
    }
  };

  const handleSignFileUpload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    await submitSignMedia(file, file.name);
  };

  const submitVoiceAudio = useCallback(
    async (audioFileOrBlob, filename) => {
      cancelInFlightRequest();
      clearReferenceMedia();
      const seq = requestSeqRef.current;
      const controller = new AbortController();
      activeControllerRef.current = controller;

      setIsSubmitting(true);
      setVoiceResult(null);
      setErrorMessage('');
      setWarnings([]);

      try {
        const result = await transcribeVoice(audioFileOrBlob, {
          filename,
          language: sourceLanguage,
          signal: controller.signal,
          getAccessTokenSilently: tokenGetter,
        });
        if (seq !== requestSeqRef.current) return;
        setVoiceResult(result);
        setEditableTranscript(result.transcript || '');
        if (result.status === 'transcribed' && result.transcript) {
          setOutputText(result.transcript);
          setOutputMeta({
            authMode: result.auth_mode,
            requestedAction: 'speech-to-text',
            requestId: result.request_id,
          });
        } else {
          setOutputText('');
          setOutputMeta(null);
        }
      } catch (err) {
        if (seq !== requestSeqRef.current || err.isCancelled) return;
        setVoiceResult(null);
        setErrorMessage(err.message || 'Speech-to-text (ASR) request failed.');
      } finally {
        if (seq === requestSeqRef.current) {
          activeControllerRef.current = null;
          setIsSubmitting(false);
          setMicStatusText('');
        }
      }
    },
    [cancelInFlightRequest, clearReferenceMedia, sourceLanguage, tokenGetter]
  );

  const handleStartMicrophone = async () => {
    setErrorMessage('');
    setMicStatusText('');
    setVoiceResult(null);
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') {
      setErrorMessage('Microphone capture (getUserMedia) is not supported in this browser.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
      micStreamRef.current = stream;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      audioCtxRef.current = ctx;

      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);
      audioProcRef.current = processor;
      audioChunksRef.current = [];

      processor.onaudioprocess = (ev) => {
        const channelData = ev.inputBuffer.getChannelData(0);
        audioChunksRef.current.push(new Float32Array(channelData));
      };

      source.connect(processor);
      processor.connect(ctx.destination);
      setIsMicRecording(true);
      setMicStatusText('Listening... Speak clearly, then click "Stop & Transcribe".');
    } catch (err) {
      stopMicCapture();
      if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
        setErrorMessage('Microphone permission denied. Allow microphone access or upload an audio file.');
      } else if (err?.name === 'NotFoundError' || err?.name === 'DevicesNotFoundError') {
        setErrorMessage('No microphone device found. Connect a microphone or upload an audio file.');
      } else {
        setErrorMessage(err?.message || 'Unable to access microphone.');
      }
    }
  };

  const handleStopAndTranscribeMic = async () => {
    const chunks = audioChunksRef.current.slice();
    const sampleRate = audioCtxRef.current?.sampleRate || 44100;
    stopMicCapture();
    if (!chunks.length) {
      setErrorMessage('No audio samples captured. Please try recording again.');
      return;
    }
    const merged = mergeFloat32Chunks(chunks);
    const wavBlob = encodeWavBlob(merged, sampleRate);
    setMicStatusText('Uploading WAV recording for transcription...');
    await submitVoiceAudio(wavBlob, 'mic-recording.wav');
  };

  const handleVoiceFileUpload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    await submitVoiceAudio(file, file.name);
  };

  const handleConfirmTranscriptAction = async (targetAction) => {
    if (!editableTranscript.trim()) {
      setErrorMessage('Transcript cannot be blank. Edit or record speech first.');
      return;
    }
    setInputText(editableTranscript);
    if (targetAction === 'text-to-sign') {
      setMode('text-to-sign');
    }
    await handleTextSubmit(editableTranscript, null, targetAction);
  };

  const handleTogglePlay = async () => {
    const vid = videoRef.current;
    if (!vid) return;
    if (vid.paused) {
      try {
        await vid.play();
      } catch {
        setErrorMessage('Unable to start reference video playback.');
      }
    } else {
      vid.pause();
    }
  };

  const handleReplay = async () => {
    const vid = videoRef.current;
    if (!vid) return;
    vid.currentTime = 0;
    setVideoTime(0);
    try {
      await vid.play();
    } catch {
      setErrorMessage('Unable to replay reference video.');
    }
  };

  const handleSeek = (e) => {
    const nextTime = Number(e.target.value);
    setVideoTime(nextTime);
    if (videoRef.current) {
      videoRef.current.currentTime = nextTime;
    }
  };

  const recognitionAvailable = Boolean(statusState.models?.recognition?.available);
  const asrAvailable = Boolean(statusState.models?.asr?.available);
  const languagesList = statusState.models?.supported_languages?.length
    ? statusState.models.supported_languages
    : FALLBACK_LANGUAGES;
  const translationDirections = statusState.models?.translation_directions || {};
  const indicEnReady = Boolean(translationDirections['indic-en']?.available);
  const enIndicReady = Boolean(translationDirections['en-indic']?.available);

  const statusPill = (() => {
    if (statusState.loading) {
      return {
        dotClass: 'bg-outline',
        label: 'Checking Backend Status...',
      };
    }
    if (!statusState.online) {
      return {
        dotClass: 'bg-error',
        label: 'Backend Offline (127.0.0.1:8000)',
      };
    }
    if (recognitionAvailable && statusState.models?.reference_catalog?.available) {
      return {
        dotClass: 'bg-[#059669]',
        label: '10-Phrase Pilot Recognition & Reference Ready',
      };
    }
    if (statusState.models?.reference_catalog?.available) {
      return {
        dotClass: 'bg-[#059669]',
        label: `Text + ${pilotPhrases.length || 10} Pilot Reference Clips Ready`,
      };
    }
    return {
      dotClass: 'bg-[#059669]',
      label: 'Text API Ready • ML Models Pending',
    };
  })();

  return (
    <div className="flex flex-col w-full">
      <div className="flex flex-col gap-space-lg w-full max-w-7xl mx-auto">

        {/* Header Section */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-space-sm pt-space-xs">
          <div>
            <h1 className="font-headline-lg text-headline-lg text-on-surface tracking-tight">Translation Hub</h1>
            <p className="font-body-md text-body-md text-on-surface-variant">Convert between Text, Speech and ISL</p>
          </div>
          <button
            type="button"
            onClick={loadBackendStatus}
            title="Refresh backend readiness status"
            className="flex items-center gap-space-sm bg-surface-container-low px-space-md py-1.5 rounded-full shadow-sm self-start sm:self-auto border border-surface-variant/30 hover:bg-surface-container transition"
          >
            <span className={`inline-block w-2.5 h-2.5 rounded-full ${statusPill.dotClass}`}></span>
            <span className="font-label-md text-label-md text-on-surface font-semibold">{statusPill.label}</span>
          </button>
        </div>

        {/* Mode Selector Navigation */}
        <div className="w-full bg-surface-container-lowest rounded-xl p-1.5 shadow-sm overflow-x-auto border border-surface-container-high/40">
          <div className="flex items-center gap-1.5 min-w-max" role="tablist">
            <button
              role="tab"
              aria-selected={mode === 'sign-to-text'}
              className={`flex items-center gap-space-sm px-space-lg py-2.5 rounded-lg font-headline-sm text-headline-sm transition-all ${
                mode === 'sign-to-text'
                  ? 'bg-primary-container text-on-primary shadow-sm'
                  : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container-low'
              }`}
              type="button"
              onClick={() => setMode('sign-to-text')}
            >
              <span className="material-symbols-outlined text-[20px]">photo_camera</span>
              <span>Sign to Text</span>
            </button>

            <button
              role="tab"
              aria-selected={mode === 'speech-to-text'}
              className={`flex items-center gap-space-sm px-space-lg py-2.5 rounded-lg font-headline-sm text-headline-sm transition-all ${
                mode === 'speech-to-text'
                  ? 'bg-primary-container text-on-primary shadow-sm'
                  : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container-low'
              }`}
              type="button"
              onClick={() => setMode('speech-to-text')}
            >
              <span className="material-symbols-outlined text-[20px]">mic</span>
              <span>Speech to Text</span>
            </button>

            <button
              role="tab"
              aria-selected={mode === 'text-to-speech'}
              className={`flex items-center gap-space-sm px-space-lg py-2.5 rounded-lg font-headline-sm text-headline-sm transition-all ${
                mode === 'text-to-speech'
                  ? 'bg-primary-container text-on-primary shadow-sm'
                  : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container-low'
              }`}
              type="button"
              onClick={() => setMode('text-to-speech')}
            >
              <span className="material-symbols-outlined text-[20px]">text_fields</span>
              <span>Text to Speech</span>
            </button>

            <button
              role="tab"
              aria-selected={mode === 'text-to-sign'}
              className={`flex items-center gap-space-sm px-space-lg py-2.5 rounded-lg font-headline-sm text-headline-sm transition-all ${
                mode === 'text-to-sign'
                  ? 'bg-primary-container text-on-primary shadow-sm'
                  : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container-low'
              }`}
              type="button"
              onClick={() => setMode('text-to-sign')}
            >
              <span className="material-symbols-outlined text-[20px]">sign_language</span>
              <span>Text to Sign</span>
            </button>
          </div>
        </div>

        {/* Two-Column Workspace Layout */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-lg items-stretch">

          {/* Left Column: Input / Record Card */}
          <div className="lg:col-span-6 flex flex-col justify-between bg-surface-container-lowest rounded-xl p-space-xl shadow-sm min-h-[460px] relative overflow-hidden group border border-surface-container-high/40">
            <div className="absolute -top-24 -left-24 w-72 h-72 rounded-full bg-primary-fixed/30 filter blur-3xl pointer-events-none"></div>

            <div className="flex-1 flex flex-col items-center justify-center text-center my-auto py-space-md relative z-10 w-full">
              {mode === 'sign-to-text' && (
                <>
                  {cameraActive ? (
                    <div className="w-full mb-space-md">
                      <div className="relative w-full rounded-xl overflow-hidden bg-black aspect-video border border-surface-container-high/60">
                        <video
                          ref={cameraVideoRef}
                          autoPlay
                          muted
                          playsInline
                          className="w-full h-full object-cover"
                        />
                        <div className="absolute top-3 left-3 bg-inverse-surface/80 text-inverse-on-surface px-2.5 py-1 rounded-full text-label-sm font-semibold flex items-center gap-1.5">
                          <span className={`w-2 h-2 rounded-full ${isRecording ? 'bg-error animate-pulse' : 'bg-[#059669]'}`}></span>
                          <span>{isRecording ? 'Recording Local Capture' : 'Live Camera Preview'}</span>
                        </div>
                      </div>
                      {cameraStatusText && (
                        <p className="font-body-sm text-body-sm text-on-surface-variant mt-2">{cameraStatusText}</p>
                      )}
                    </div>
                  ) : (
                    <>
                      <div className="w-20 h-20 rounded-2xl bg-surface-container-low flex items-center justify-center text-primary-container shadow-sm mb-space-lg">
                        <span className="material-symbols-outlined text-[42px]">photo_camera</span>
                      </div>
                      <h2 className="font-headline-md text-headline-md text-on-surface mb-space-xs font-bold">
                        {recognitionAvailable ? 'Record or Upload ISL Sign Video' : 'ISL Sign Recognition Unavailable'}
                      </h2>
                      <p className="font-body-md text-body-md text-on-surface-variant max-w-md mb-space-md">
                        {statusState.models?.recognition?.message ||
                          'Closed-set 10-phrase pilot recognition. Start camera explicitly or upload a trimmed MP4/MOV/AVI/WEBM clip.'}
                      </p>
                      <div className="flex items-center justify-center gap-2 mb-space-lg">
                        <label htmlFor="signTargetLang" className="font-label-sm text-label-sm text-on-surface-variant">
                          Caption Language:
                        </label>
                        <select
                          id="signTargetLang"
                          value={targetLanguage}
                          onChange={(e) => {
                            setTargetLanguage(e.target.value);
                            setSignPrediction(null);
                            setOutputText('');
                          }}
                          className="rounded-lg border border-surface-container-high bg-surface px-2.5 py-1 text-label-md text-on-surface"
                        >
                          {languagesList.map((lang) => (
                            <option key={lang.code} value={lang.code}>
                              {lang.native_label} ({lang.name})
                            </option>
                          ))}
                        </select>
                      </div>
                    </>
                  )}

                  <div className="flex flex-wrap items-center justify-center gap-space-sm w-full">
                    {!cameraActive ? (
                      <button
                        className="flex items-center gap-space-sm bg-primary-container hover:bg-primary text-on-primary font-headline-sm text-headline-sm px-space-lg py-2.5 rounded-lg shadow-sm transition-all disabled:opacity-60"
                        type="button"
                        disabled={!recognitionAvailable || isSubmitting}
                        onClick={handleStartCamera}
                      >
                        <span className="material-symbols-outlined text-[20px]">videocam</span>
                        <span>Start Camera</span>
                      </button>
                    ) : (
                      <>
                        {!isRecording ? (
                          <button
                            className="flex items-center gap-space-sm bg-primary-container hover:bg-primary text-on-primary font-headline-sm text-headline-sm px-space-lg py-2.5 rounded-lg shadow-sm transition-all disabled:opacity-60"
                            type="button"
                            disabled={isSubmitting}
                            onClick={handleStartRecording}
                          >
                            <span className="material-symbols-outlined text-[20px]">radio_button_checked</span>
                            <span>Start Recording</span>
                          </button>
                        ) : (
                          <button
                            className="flex items-center gap-space-sm bg-error hover:bg-error/90 text-on-error font-headline-sm text-headline-sm px-space-lg py-2.5 rounded-lg shadow-sm transition-all"
                            type="button"
                            onClick={handleStopAndRecognize}
                          >
                            <span className="material-symbols-outlined text-[20px]">stop_circle</span>
                            <span>Stop &amp; Recognize</span>
                          </button>
                        )}
                        <button
                          className="flex items-center gap-space-sm bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-space-md py-2.5 rounded-lg transition-all"
                          type="button"
                          onClick={stopCameraAndRecorder}
                        >
                          <span className="material-symbols-outlined text-[20px]">close</span>
                          <span>Stop Camera</span>
                        </button>
                      </>
                    )}

                    <button
                      className="flex items-center gap-space-sm bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-space-lg py-2.5 rounded-lg shadow-sm transition-all active:scale-95 disabled:opacity-60"
                      type="button"
                      disabled={isSubmitting || isRecording}
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <span className="material-symbols-outlined text-[20px] text-primary">cloud_upload</span>
                      <span>{isSubmitting ? 'Analyzing...' : 'Upload Video'}</span>
                    </button>

                    {isSubmitting && (
                      <button
                        className="flex items-center gap-space-sm bg-error/10 hover:bg-error/20 text-error font-headline-sm text-headline-sm px-space-md py-2.5 rounded-lg transition-all"
                        type="button"
                        onClick={cancelInFlightRequest}
                      >
                        <span className="material-symbols-outlined text-[18px]">cancel</span>
                        <span>Cancel</span>
                      </button>
                    )}

                    <input
                      ref={fileInputRef}
                      type="file"
                      accept="video/mp4,video/quicktime,video/x-msvideo,video/webm"
                      className="hidden"
                      onChange={handleSignFileUpload}
                    />
                  </div>
                </>
              )}

              {mode === 'speech-to-text' && (
                <div className="w-full flex flex-col items-center">
                  <div className="w-16 h-16 rounded-2xl bg-surface-container-low flex items-center justify-center text-[#059669] shadow-sm mb-space-md">
                    <span className="material-symbols-outlined text-[36px]">mic</span>
                  </div>
                  <h2 className="font-headline-md text-headline-md text-on-surface mb-space-xs font-bold">
                    Speech Recognition {asrAvailable ? 'Ready' : 'Unavailable'}
                  </h2>
                  <p className="font-body-sm text-body-sm text-on-surface-variant max-w-md mb-space-md">
                    {statusState.models?.asr?.message ||
                      'Record from microphone or upload WAV/FLAC/OGG audio. Transcripts stay in the original language for confirmation.'}
                  </p>

                  <div className="flex items-center justify-center gap-2 mb-space-md">
                    <label htmlFor="voiceSourceLang" className="font-label-sm text-label-sm text-on-surface-variant">
                      Spoken Language:
                    </label>
                    <select
                      id="voiceSourceLang"
                      value={sourceLanguage}
                      onChange={(e) => {
                        setSourceLanguage(e.target.value);
                        setVoiceResult(null);
                        setEditableTranscript('');
                        setErrorMessage('');
                      }}
                      className="rounded-lg border border-surface-container-high bg-surface px-2.5 py-1 text-label-md text-on-surface"
                    >
                      {languagesList.map((lang) => (
                        <option key={lang.code} value={lang.code}>
                          {lang.native_label} ({lang.name})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="flex flex-wrap items-center justify-center gap-space-sm w-full">
                    {!isMicRecording ? (
                      <button
                        className="flex items-center gap-space-sm bg-primary-container hover:bg-primary text-on-primary font-headline-sm text-headline-sm px-space-lg py-2.5 rounded-lg shadow-sm transition-all disabled:opacity-60"
                        type="button"
                        disabled={!asrAvailable || isSubmitting}
                        onClick={handleStartMicrophone}
                      >
                        <span className="material-symbols-outlined text-[20px]">mic</span>
                        <span>Start Microphone</span>
                      </button>
                    ) : (
                      <>
                        <button
                          className="flex items-center gap-space-sm bg-error hover:bg-error/90 text-on-error font-headline-sm text-headline-sm px-space-lg py-2.5 rounded-lg shadow-sm transition-all"
                          type="button"
                          onClick={handleStopAndTranscribeMic}
                        >
                          <span className="material-symbols-outlined text-[20px]">stop_circle</span>
                          <span>Stop &amp; Transcribe</span>
                        </button>
                        <button
                          className="flex items-center gap-space-sm bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-space-md py-2.5 rounded-lg transition-all"
                          type="button"
                          onClick={stopMicCapture}
                        >
                          <span>Cancel Mic</span>
                        </button>
                      </>
                    )}

                    <button
                      className="flex items-center gap-space-sm bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-space-lg py-2.5 rounded-lg shadow-sm transition-all active:scale-95 disabled:opacity-60"
                      type="button"
                      disabled={!asrAvailable || isSubmitting || isMicRecording}
                      onClick={() => audioInputRef.current?.click()}
                    >
                      <span className="material-symbols-outlined text-[20px] text-primary">upload_file</span>
                      <span>{isSubmitting ? 'Transcribing...' : 'Upload Audio'}</span>
                    </button>

                    {isSubmitting && (
                      <button
                        className="flex items-center gap-space-sm bg-error/10 hover:bg-error/20 text-error font-headline-sm text-headline-sm px-space-md py-2.5 rounded-lg transition-all"
                        type="button"
                        onClick={cancelInFlightRequest}
                      >
                        <span>Cancel</span>
                      </button>
                    )}

                    <input
                      ref={audioInputRef}
                      type="file"
                      accept="audio/wav,audio/flac,audio/ogg,audio/*"
                      className="hidden"
                      onChange={handleVoiceFileUpload}
                    />
                  </div>

                  {micStatusText && (
                    <p className="mt-2 font-body-sm text-body-sm text-on-surface-variant">{micStatusText}</p>
                  )}

                  {voiceResult && (
                    <div className="mt-4 w-full text-left rounded-xl border border-surface-container-high bg-surface p-space-md">
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                        <span className="font-label-md text-label-md font-semibold text-on-surface">
                          Editable Transcript ({voiceResult.language} • {voiceResult.status})
                        </span>
                        {voiceResult.timing && (
                          <span className="font-label-sm text-label-sm text-outline">
                            Model: {voiceResult.timing.model_inference_ms} ms • Total: {voiceResult.timing.end_to_end_ms} ms
                          </span>
                        )}
                      </div>
                      <textarea
                        rows={3}
                        value={editableTranscript}
                        onChange={(e) => setEditableTranscript(e.target.value)}
                        placeholder="Review or edit transcript in original language..."
                        className="w-full p-2.5 rounded-lg border border-surface-container-high bg-surface-container-lowest text-on-surface text-body-md outline-none focus:ring-2 focus:ring-primary/40"
                      />
                      <div className="flex flex-wrap justify-end gap-2 mt-2.5">
                        <button
                          type="button"
                          disabled={!editableTranscript.trim() || isSubmitting}
                          onClick={() => handleConfirmTranscriptAction('text-to-speech')}
                          className="px-3 py-1.5 rounded-lg bg-surface-container-low hover:bg-surface-container text-on-surface font-label-md font-semibold disabled:opacity-50"
                        >
                          Confirm &amp; Speak
                        </button>
                        <button
                          type="button"
                          disabled={!editableTranscript.trim() || isSubmitting}
                          onClick={() => handleConfirmTranscriptAction('text-to-sign')}
                          className="px-3 py-1.5 rounded-lg bg-primary text-on-primary font-label-md font-semibold disabled:opacity-50"
                        >
                          Confirm &amp; Show ISL
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {(mode === 'text-to-speech' || mode === 'text-to-sign') && (
                <div className="w-full text-left">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2">
                      <span className="material-symbols-outlined text-primary text-[20px]">edit_note</span>
                      <label htmlFor="textInput" className="font-headline-sm text-headline-sm text-on-surface font-semibold">
                        Enter Text (PRD FR-01)
                      </label>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        aria-label="Input language"
                        value={sourceLanguage}
                        onChange={(e) => {
                          setSourceLanguage(e.target.value);
                          clearReferenceMedia();
                          setConfirmationPrompt(null);
                          setOutputText('');
                          setErrorMessage('');
                          setWarnings([]);
                        }}
                        className="rounded-lg border border-surface-container-high bg-surface px-2 py-1 text-label-md text-on-surface"
                      >
                        {languagesList.map((lang) => (
                          <option key={lang.code} value={lang.code}>
                            {lang.native_label} ({lang.name})
                          </option>
                        ))}
                      </select>
                      {mode === 'text-to-speech' && (
                        <select
                          aria-label="Output language"
                          value={targetLanguage}
                          onChange={(e) => {
                            setTargetLanguage(e.target.value);
                            setOutputText('');
                            setErrorMessage('');
                            setWarnings([]);
                          }}
                          className="rounded-lg border border-surface-container-high bg-surface px-2 py-1 text-label-md text-on-surface"
                        >
                          {languagesList.map((lang) => (
                            <option key={lang.code} value={lang.code}>
                              Out: {lang.native_label}
                            </option>
                          ))}
                        </select>
                      )}
                      <span className="font-label-sm text-label-sm text-on-surface-variant">
                        {inputText.length}/2000
                      </span>
                    </div>
                  </div>
                  <div className="mb-2 text-label-sm text-on-surface-variant flex flex-wrap gap-2">
                    <span>
                      IndicTrans2 ({sourceLanguage === 'en' ? 'en-indic' : 'indic-en'}):{' '}
                      <strong>
                        {sourceLanguage === 'en'
                          ? enIndicReady
                            ? 'Ready'
                            : 'Unavailable (Phrase table fallback)'
                          : indicEnReady
                          ? 'Ready'
                          : 'Unavailable (Phrase table fallback)'}
                      </strong>
                    </span>
                  </div>
                  <textarea
                    id="textInput"
                    rows={4}
                    maxLength={2000}
                    value={inputText}
                    onChange={(e) => {
                      setInputText(e.target.value);
                      clearReferenceMedia();
                      setConfirmationPrompt(null);
                      setErrorMessage('');
                      setWarnings([]);
                    }}
                    placeholder={
                      mode === 'text-to-sign'
                        ? 'Type a phrase in English, தமிழ், తెలుగు, ಕನ್ನಡ, മലയാളം, or हिन्दी...'
                        : 'Type text (e.g., I do not need 2 tickets?) to validate and speak...'
                    }
                    className="w-full p-space-md rounded-xl border border-surface-container-high bg-surface text-on-surface text-body-md outline-none focus:ring-2 focus:ring-primary/40 focus:border-primary transition"
                  />

                  {confirmationPrompt && (
                    <div className="mt-3 rounded-xl border border-primary/40 bg-primary-fixed/20 p-space-md text-body-sm">
                      <p className="font-semibold text-on-surface mb-1">
                        Confirm English Meaning ({confirmationPrompt.translationSource} • {confirmationPrompt.reviewStatus})
                      </p>
                      <p className="text-on-surface-variant mb-2">
                        Intermediate English: &ldquo;{confirmationPrompt.englishIntermediate}&rdquo;
                      </p>
                      <button
                        type="button"
                        onClick={() => handleTextSubmit(null, confirmationPrompt.englishIntermediate)}
                        className="px-3 py-1.5 rounded-lg bg-primary text-on-primary font-label-md font-semibold"
                      >
                        Confirm Meaning &amp; Show ISL
                      </button>
                    </div>
                  )}

                  {mode === 'text-to-sign' && pilotPhrases.length > 0 && (
                    <div className="mt-3">
                      <p className="font-label-sm text-label-sm text-on-surface-variant mb-1.5 font-semibold">
                        Pilot Review Phrases (Dataset example · awaiting ISL review):
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {pilotPhrases.map((p) => (
                          <button
                            key={p.phrase_id}
                            type="button"
                            onClick={() => {
                              setInputText(p.phrase);
                              handleTextSubmit(p.phrase);
                            }}
                            className="px-2.5 py-1 rounded-full text-label-sm bg-surface-container-low hover:bg-primary-fixed/40 text-on-surface border border-surface-container-high/60 transition"
                          >
                            {p.phrase}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="flex justify-end gap-2 mt-3">
                    <button
                      type="button"
                      disabled={isSubmitting}
                      onClick={() => handleTextSubmit()}
                      className="px-space-lg py-2.5 rounded-lg bg-primary-container hover:bg-primary text-on-primary font-headline-sm text-headline-sm shadow-sm transition-all disabled:opacity-60"
                    >
                      {isSubmitting
                        ? 'Processing...'
                        : mode === 'text-to-speech'
                        ? 'Process & Speak'
                        : 'Show ISL Reference'}
                    </button>
                  </div>
                </div>
              )}

              {errorMessage && (
                <div
                  role="alert"
                  className="mt-4 w-full text-left rounded-xl border border-error/30 bg-error/10 px-space-md py-3 text-body-sm text-error"
                >
                  {errorMessage}
                </div>
              )}

              {warnings.length > 0 && (
                <div className="mt-3 w-full text-left rounded-xl border border-surface-variant/50 bg-surface-container-low px-space-md py-2.5 text-body-sm text-on-surface-variant">
                  {warnings.map((w, idx) => (
                    <p key={idx}>{w}</p>
                  ))}
                </div>
              )}
            </div>

            {/* Bottom Helper / Meta Info */}
            <div className="pt-space-md text-center border-none relative z-10">
              <span className="font-label-sm text-label-sm text-outline tracking-wide uppercase font-semibold">
                {mode === 'sign-to-text'
                  ? 'Closed-set 10-phrase pilot • MP4/MOV/AVI/WEBM • Recordings are not retained'
                  : mode === 'speech-to-text'
                  ? 'ASR provider pending • Accepts audio test uploads'
                  : mode === 'text-to-sign'
                  ? 'Whole-phrase pilot lookup • Never discards negation, names, numbers or questions'
                  : 'English text pipeline active • Preserves punctuation, negation & numbers'}
              </span>
            </div>
          </div>

          {/* Right Column: Output Card */}
          <div className="lg:col-span-6 flex flex-col bg-surface-container-lowest rounded-xl p-space-xl shadow-sm min-h-[460px] justify-between border border-surface-container-high/40">
            <div>
              {/* Card Header & Output Mode Tabs */}
              <div className="flex items-center justify-between pb-space-md">
                <div className="flex items-center gap-space-sm">
                  <h2 className="font-headline-md text-headline-md text-on-surface font-bold">Output</h2>
                  <span className="font-label-sm text-label-sm px-2 py-0.5 rounded-full bg-surface-container-low text-primary font-semibold">
                    {outputMeta ? (outputMeta.authMode === 'authenticated' ? 'Authenticated' : 'Guest') : 'Standby'}
                  </span>
                </div>
                {/* Output Format Switcher */}
                <div className="flex items-center bg-surface-container-low p-1 rounded-lg">
                  <button
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md font-headline-sm text-headline-sm transition-all ${
                      outputTab === 'text'
                        ? 'bg-surface-container-lowest text-primary-container shadow-sm'
                        : 'text-on-surface-variant hover:text-on-surface'
                    }`}
                    type="button"
                    onClick={() => setOutputTab('text')}
                  >
                    <span className="material-symbols-outlined text-[16px]">subject</span>
                    <span>Text</span>
                  </button>
                  <button
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md font-headline-sm text-headline-sm transition-all ${
                      outputTab === 'speech'
                        ? 'bg-surface-container-lowest text-primary-container shadow-sm'
                        : 'text-on-surface-variant hover:text-on-surface'
                    }`}
                    type="button"
                    onClick={() => {
                      setOutputTab('speech');
                      const speakable =
                        mode === 'sign-to-text'
                          ? signPrediction?.status === 'recognized'
                            ? outputText
                            : ''
                          : outputText || inputText;
                      if (speakable) {
                        speakText(speakable, mode === 'text-to-speech' || mode === 'sign-to-text' ? targetLanguage : 'en');
                      }
                    }}
                  >
                    <span className="material-symbols-outlined text-[16px]">volume_up</span>
                    <span>Speech</span>
                  </button>
                </div>
              </div>

              {/* Output Transcription Dialogue Banner */}
              <div className="bg-surface-container-low rounded-lg p-space-md flex items-center justify-between shadow-sm mb-space-sm transition-colors border border-surface-container-high/30">
                <div className="flex items-center gap-space-md min-w-0 pr-2">
                  <div className="w-8 h-8 rounded-lg bg-surface-container-lowest flex items-center justify-center text-primary-container shadow-sm shrink-0">
                    <span className="material-symbols-outlined text-[18px]">translate</span>
                  </div>
                  <p className="font-headline-sm text-headline-sm text-on-surface font-semibold break-words">
                    {outputText ||
                      (mode === 'sign-to-text'
                        ? 'No supported model prediction yet. Upload or record one of the 10 pilot phrases.'
                        : 'No processed output yet. Submit text or speech to see the backend response.')}
                  </p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    disabled={mode === 'sign-to-text' && signPrediction?.status !== 'recognized'}
                    className={`w-9 h-9 rounded-lg bg-surface-container-lowest hover:bg-primary-container hover:text-on-primary text-primary flex items-center justify-center transition-all shadow-sm disabled:opacity-40 disabled:cursor-not-allowed ${
                      speechSpeaking ? 'scale-105 bg-primary-container text-on-primary' : ''
                    }`}
                    type="button"
                    onClick={() =>
                      speakText(
                        outputText || inputText,
                        mode === 'text-to-speech' || mode === 'sign-to-text' ? targetLanguage : sourceLanguage
                      )
                    }
                    title="Speak / Replay output"
                    aria-label="Speak or replay output"
                  >
                    <span className="material-symbols-outlined text-[20px]">
                      {lastSpoken.text ? 'replay' : 'volume_up'}
                    </span>
                  </button>
                  {speechSpeaking && (
                    <button
                      type="button"
                      onClick={stopSpeechPlayback}
                      title="Stop speech playback"
                      aria-label="Stop speech playback"
                      className="w-9 h-9 rounded-lg bg-error/15 text-error hover:bg-error/25 flex items-center justify-center transition-all shadow-sm"
                    >
                      <span className="material-symbols-outlined text-[20px]">stop</span>
                    </button>
                  )}
                </div>
              </div>
              {/* Separate Browser & Server TTS Readiness */}
              <div className="mb-space-md text-label-sm text-on-surface-variant flex flex-wrap justify-between gap-2 px-1">
                <span>
                  Browser Voice ({targetLanguage}):{' '}
                  <strong>
                    {findMatchingBrowserVoice(targetLanguage)
                      ? findMatchingBrowserVoice(targetLanguage).name
                      : targetLanguage === 'en'
                      ? 'Default browser voice'
                      : 'Unavailable'}
                  </strong>
                </span>
                <span>
                  Server TTS:{' '}
                  <strong>
                    {statusState.models?.tts_details?.server_available ? 'Ready' : 'Unavailable (503)'}
                  </strong>
                </span>
              </div>
            </div>

            {/* Sign-to-Text Model Prediction Panel OR Text-to-Sign Reference Video */}
            {mode === 'sign-to-text' ? (
              <div className="flex-1 flex flex-col justify-between bg-surface-container rounded-xl p-space-lg border border-surface-container-high/30 min-h-[280px]">
                {signPrediction ? (
                  <div className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-headline-sm text-headline-sm text-on-surface font-bold">
                        Model prediction
                      </span>
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-label-sm font-semibold ${
                          signPrediction.status === 'recognized'
                            ? 'bg-[#059669]/15 text-[#059669]'
                            : 'bg-error/15 text-error'
                        }`}
                      >
                        {signPrediction.status}
                      </span>
                    </div>

                    <p className="font-body-md text-body-md text-on-surface">
                      {signPrediction.message}
                    </p>

                    {signPrediction.english_caption && (
                      <div className="rounded-lg bg-surface-container-lowest p-3 border border-surface-container-high/50 text-body-sm">
                        <div className="flex flex-wrap justify-between gap-2">
                          <span className="font-semibold text-on-surface">
                            Phrase: &ldquo;{signPrediction.localized_caption || signPrediction.english_caption}&rdquo;
                          </span>
                          <span className="text-on-surface-variant">
                            Score (uncalibrated): {signPrediction.raw_softmax_score}
                          </span>
                        </div>
                        {signPrediction.localized_caption &&
                          signPrediction.localized_caption !== signPrediction.english_caption && (
                            <div className="text-label-sm text-on-surface-variant mt-1">
                              English: &ldquo;{signPrediction.english_caption}&rdquo; ({signPrediction.caption_source} •{' '}
                              {signPrediction.caption_review_status})
                            </div>
                          )}
                        <div className="text-label-sm text-outline mt-1">
                          {signPrediction.phrase_id} • {signPrediction.model_version}
                        </div>
                      </div>
                    )}

                    {signPrediction.timing && (
                      <div className="text-label-sm text-on-surface-variant flex flex-wrap gap-3">
                        <span>Preprocess: {signPrediction.timing.preprocessing_ms} ms</span>
                        <span>Model: {signPrediction.timing.model_inference_ms} ms</span>
                        <span>End-to-end: {signPrediction.timing.end_to_end_ms} ms</span>
                      </div>
                    )}

                    {!signPrediction.rejection_validated && (
                      <div className="rounded-lg bg-surface-container-low px-3 py-2 text-body-sm text-on-surface-variant border border-surface-variant/40">
                        Limitation: Out-of-vocabulary rejection is unvalidated. Raw softmax is not a calibrated probability.
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="flex-1 flex flex-col items-center justify-center text-center">
                    <span className="material-symbols-outlined text-[40px] text-outline mb-2">
                      psychology
                    </span>
                    <p className="font-headline-sm text-headline-sm text-on-surface font-semibold mb-1">
                      Model prediction (10-Phrase Closed-Set Pilot)
                    </p>
                    <p className="font-body-sm text-body-sm text-on-surface-variant max-w-md">
                      Supported vocabulary:{' '}
                      {pilotPhrases.length
                        ? pilotPhrases.map((p) => p.phrase).join(', ')
                        : '10 pilot ISL-CSLRT phrases'}
                      .
                    </p>
                  </div>
                )}

                <div className="pt-3 mt-3 border-t border-surface-container-high/40 text-label-sm text-outline">
                  Uncertain or low-motion results are withheld from automatic speech and avatar output.
                </div>
              </div>
            ) : (
              <div className="flex-1 flex flex-col justify-between bg-surface-container rounded-xl overflow-hidden relative shadow-sm min-h-[320px] border border-surface-container-high/30">
                {/* Output View Switcher: Human Reference Video vs 3D Avatar */}
                <div className="px-space-md py-2 bg-surface-container-lowest border-b border-surface-container-high/40 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1 bg-surface-container-low p-0.5 rounded-lg">
                    <button
                      type="button"
                      onClick={() => setVisualMode('video')}
                      className={`px-3 py-1 rounded-md text-label-md font-semibold transition ${
                        visualMode === 'video'
                          ? 'bg-primary text-on-primary shadow-sm'
                          : 'text-on-surface-variant hover:text-on-surface'
                      }`}
                    >
                      Reference Video
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setVisualMode('avatar');
                        if (!avatarPlan && (outputText || inputText)) {
                          requestAvatarForActivePhrase(
                            outputText || inputText,
                            targetLanguage,
                            referenceMedia?.phraseId || null
                          );
                        }
                      }}
                      className={`px-3 py-1 rounded-md text-label-md font-semibold transition ${
                        visualMode === 'avatar'
                          ? 'bg-primary text-on-primary shadow-sm'
                          : 'text-on-surface-variant hover:text-on-surface'
                      }`}
                    >
                      3D Avatar
                    </button>
                  </div>

                  <button
                    type="button"
                    onClick={loadAvatarTestSequence}
                    className="px-2.5 py-1 rounded-lg border border-surface-container-high bg-surface hover:bg-surface-container-low text-label-sm font-semibold text-on-surface transition"
                    title="Run 6-second procedural rig check (arm-check + finger-check)"
                  >
                    Animation test — not ISL
                  </button>
                </div>

                {visualMode === 'avatar' ? (
                  <div className="flex-1 flex flex-col justify-between">
                    {avatarPlan ? (
                      <>
                        <div className="relative w-full h-[270px] bg-gradient-to-b from-surface-container-low to-surface-container">
                          <AvatarViewer
                            plan={avatarPlan}
                            playing={avatarPlaying}
                            speed={avatarSpeed}
                            replayKey={avatarReplayKey}
                            onProgress={(seconds, total, clipName) =>
                              setAvatarProgress({ seconds, total, clipName })
                            }
                            onEnded={() => setAvatarPlaying(false)}
                            onError={(msg) => {
                              setAvatarPlaying(false);
                              setAvatarError(msg);
                            }}
                          />
                          <div className="absolute top-2 left-3 flex flex-wrap gap-1.5 pointer-events-none">
                            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-[#b45309]/15 text-[#b45309] border border-[#b45309]/30">
                              {avatarPlan.review_status === 'animation_test'
                                ? 'Animation test — not ISL'
                                : 'Reviewed 3D ISL'}
                            </span>
                            {avatarProgress.clipName && (
                              <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-surface-container-lowest/90 text-on-surface-variant">
                                Clip: {avatarProgress.clipName}
                              </span>
                            )}
                          </div>
                        </div>

                        {avatarError && (
                          <div role="alert" className="mx-space-md my-2 rounded-lg bg-error/10 border border-error/30 px-3 py-2 text-body-sm text-error">
                            {avatarError}
                          </div>
                        )}

                        <div className="px-space-md py-2 bg-surface-container-low border-t border-surface-container-high/40 flex flex-wrap items-center justify-between gap-2 text-body-sm">
                          <span className="font-medium text-on-surface">
                            Caption: &ldquo;{avatarPlan.caption}&rdquo;
                          </span>
                          <span className="text-label-sm text-on-surface-variant">
                            {avatarProgress.seconds.toFixed(1)}s / {(avatarProgress.total || 6).toFixed(1)}s
                          </span>
                        </div>

                        <div className="p-space-md bg-surface-container-lowest flex flex-wrap items-center justify-between gap-2 border-t border-surface-container-high/40">
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => setAvatarPlaying((p) => !p)}
                              className="flex items-center gap-1.5 bg-primary hover:bg-primary-container text-on-primary font-headline-sm text-headline-sm px-3.5 py-1.5 rounded-lg shadow-sm transition"
                            >
                              <span className="material-symbols-outlined text-[18px]">
                                {avatarPlaying ? 'pause' : 'play_arrow'}
                              </span>
                              <span>{avatarPlaying ? 'Pause' : 'Play'}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setAvatarPlaying(false);
                                setAvatarReplayKey((k) => k + 1);
                              }}
                              className="flex items-center gap-1 bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-3 py-1.5 rounded-lg transition"
                            >
                              <span className="material-symbols-outlined text-[18px]">stop</span>
                              <span>Stop</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setAvatarPlaying(true);
                                setAvatarReplayKey((k) => k + 1);
                              }}
                              className="flex items-center gap-1 bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-3 py-1.5 rounded-lg transition"
                            >
                              <span className="material-symbols-outlined text-[18px]">replay</span>
                              <span>Replay</span>
                            </button>
                          </div>
                          <div className="flex items-center gap-2">
                            <label htmlFor="avatarSpeed" className="text-label-sm text-on-surface-variant">
                              Speed
                            </label>
                            <select
                              id="avatarSpeed"
                              value={avatarSpeed}
                              onChange={(e) => setAvatarSpeed(Number(e.target.value))}
                              className="rounded-lg border border-surface-container-high bg-surface px-2 py-1 text-label-md text-on-surface"
                            >
                              <option value={0.5}>0.5x</option>
                              <option value={1}>1.0x</option>
                              <option value={1.5}>1.5x</option>
                              <option value={2}>2.0x</option>
                            </select>
                          </div>
                        </div>
                      </>
                    ) : (
                      <div className="flex-1 flex flex-col items-center justify-center p-space-lg text-center min-h-[220px] gap-3">
                        <span className="material-symbols-outlined text-[40px] text-outline">
                          accessibility_new
                        </span>
                        <p className="font-headline-sm text-headline-sm text-on-surface font-semibold">
                          3D Avatar Viewer (0 Reviewed ISL Phrases)
                        </p>
                        <p className="font-body-sm text-body-sm text-on-surface-variant max-w-md">
                          {avatarNotice?.message ||
                            avatarError ||
                            'The supplied ISL-CSLRT corpus provides human reference videos and text annotations, not ready-made 3D signing clips. Test movements are kept separate.'}
                        </p>
                        <div className="flex flex-wrap items-center justify-center gap-2">
                          {referenceMedia && (
                            <button
                              type="button"
                              onClick={() => setVisualMode('video')}
                              className="px-3 py-1.5 rounded-lg bg-primary text-on-primary text-label-md font-semibold shadow-sm transition"
                            >
                              Switch to Human Reference Video
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={loadAvatarTestSequence}
                            className="px-3 py-1.5 rounded-lg bg-surface-container-lowest border border-surface-container-high text-on-surface text-label-md font-semibold hover:bg-surface-container-low transition"
                          >
                            Run Animation Test (not ISL)
                          </button>
                        </div>
                      </div>
                    )}

                    <div className="px-space-md py-2 bg-surface-container-lowest flex flex-wrap items-center justify-between gap-2 border-t border-surface-container-high/40 text-label-sm text-on-surface-variant">
                      <span>
                        Viewer:{' '}
                        <strong>
                          {statusState.models?.avatar_details?.viewer_ready ? 'Ready (WebGL)' : 'Unavailable'}
                        </strong>
                      </span>
                      <span>
                        Approved 3D ISL phrases:{' '}
                        <strong>{statusState.models?.avatar_details?.reviewed_phrase_count ?? 0}</strong>
                      </span>
                    </div>
                  </div>
                ) : referenceMedia ? (
                  <>
                    <div className="relative w-full bg-black flex items-center justify-center min-h-[220px]">
                      <video
                        ref={videoRef}
                        key={referenceMedia.clipId}
                        src={`${API_BASE_URL}${referenceMedia.mediaUrl}`}
                        playsInline
                        preload="metadata"
                        className="w-full max-h-[260px] object-contain"
                        onLoadedMetadata={(e) => {
                          setVideoDuration(e.currentTarget.duration || 0);
                          e.currentTarget.playbackRate = playbackSpeed;
                        }}
                        onTimeUpdate={(e) => setVideoTime(e.currentTarget.currentTime || 0)}
                        onPlay={() => setIsVideoPlaying(true)}
                        onPause={() => setIsVideoPlaying(false)}
                        onEnded={() => setIsVideoPlaying(false)}
                        onError={() => {
                          clearReferenceMedia();
                          setErrorMessage('Failed to load the reference video stream from the backend.');
                        }}
                      >
                        Your browser does not support HTML5 video playback.
                      </video>

                      <div className="absolute top-3 left-3 flex flex-wrap items-center gap-2">
                        <SampleDataBadge label={`Human Footage · ${referenceMedia.reviewLabel}`} />
                      </div>
                    </div>

                    {/* Captions & Metadata Strip */}
                    <div className="px-space-md py-2 bg-surface-container-low border-t border-surface-container-high/40 flex flex-wrap items-center justify-between gap-2 text-body-sm">
                      <div className="text-on-surface font-medium">
                        <span>Caption: &ldquo;{referenceMedia.caption}&rdquo;</span>
                        {referenceMedia.gloss && (
                          <span className="ml-2 text-on-surface-variant">• Gloss: {referenceMedia.gloss}</span>
                        )}
                      </div>
                      <span className="font-label-sm text-label-sm text-outline">
                        {referenceMedia.phraseId}
                      </span>
                    </div>

                    {/* Video Controls: Seek, Play/Pause, Replay, Speed */}
                    <div className="p-space-md bg-surface-container-lowest flex flex-col gap-2 border-t border-surface-container-high/40">
                      <div className="flex items-center gap-3">
                        <span className="font-label-sm text-label-sm text-on-surface-variant w-12">
                          {formatSeconds(videoTime)}
                        </span>
                        <input
                          type="range"
                          aria-label="Seek reference video"
                          min={0}
                          max={videoDuration || 0}
                          step={0.05}
                          value={videoTime}
                          onChange={handleSeek}
                          className="flex-1 accent-primary cursor-pointer"
                        />
                        <span className="font-label-sm text-label-sm text-on-surface-variant w-12 text-right">
                          {formatSeconds(videoDuration)}
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={handleTogglePlay}
                            className="flex items-center gap-1.5 bg-primary hover:bg-primary-container text-on-primary font-headline-sm text-headline-sm px-4 py-1.5 rounded-lg shadow-sm transition"
                          >
                            <span className="material-symbols-outlined text-[18px]">
                              {isVideoPlaying ? 'pause' : 'play_arrow'}
                            </span>
                            <span>{isVideoPlaying ? 'Pause' : 'Play'}</span>
                          </button>

                          <button
                            type="button"
                            onClick={handleReplay}
                            className="flex items-center gap-1.5 bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-3 py-1.5 rounded-lg transition"
                          >
                            <span className="material-symbols-outlined text-[18px]">replay</span>
                            <span>Replay</span>
                          </button>
                        </div>

                        <div className="flex items-center gap-2">
                          <label htmlFor="playbackSpeed" className="font-label-sm text-label-sm text-on-surface-variant">
                            Speed
                          </label>
                          <select
                            id="playbackSpeed"
                            value={playbackSpeed}
                            onChange={(e) => setPlaybackSpeed(Number(e.target.value))}
                            className="rounded-lg border border-surface-container-high bg-surface px-2 py-1 text-label-md text-on-surface"
                          >
                            <option value={0.5}>0.5x</option>
                            <option value={0.75}>0.75x</option>
                            <option value={1}>1.0x</option>
                            <option value={1.25}>1.25x</option>
                            <option value={1.5}>1.5x</option>
                          </select>
                        </div>
                      </div>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="flex-1 flex flex-col items-center justify-center p-space-lg text-center min-h-[220px]">
                      <span className="material-symbols-outlined text-[42px] text-outline mb-2">
                        smart_display
                      </span>
                      <p className="font-headline-sm text-headline-sm text-on-surface font-semibold mb-1">
                        {mode === 'text-to-sign'
                          ? 'No Reference Video Selected'
                          : 'Reference Video Output'}
                      </p>
                      <p className="font-body-sm text-body-sm text-on-surface-variant max-w-sm">
                        {mode === 'text-to-sign'
                          ? 'Submit one of the 10 pilot English phrases to play its human ISL-CSLRT reference video.'
                          : 'Switch to Text to Sign to preview human dataset reference clips for supported pilot phrases.'}
                      </p>
                    </div>

                    <div className="p-space-md bg-surface-container-lowest flex flex-wrap items-center justify-between gap-2 border-t border-surface-container-high/40">
                      <div className="flex items-center gap-space-sm text-on-surface-variant font-label-md text-label-md">
                        <span className="material-symbols-outlined text-[18px] text-outline">info</span>
                        <span>
                          3D Viewer:{' '}
                          {statusState.models?.avatar_details?.viewer_ready
                            ? `Ready (${statusState.models?.avatar_details?.reviewed_phrase_count ?? 0} approved ISL phrases)`
                            : 'Unavailable'}
                        </span>
                      </div>
                    </div>
                  </>
                )}
              </div>
            )}

          </div>
        </div>

        {/* Quick Assistive Guidance Strip */}
        <div className="w-full grid grid-cols-1 md:grid-cols-3 gap-space-md pt-space-xs">
          <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex items-center gap-space-md border border-surface-container-high/30">
            <div className="w-10 h-10 rounded-lg bg-surface-container-low flex items-center justify-center text-primary">
              <span className="material-symbols-outlined text-[22px]">fact_check</span>
            </div>
            <div>
              <div className="font-headline-sm text-headline-sm text-on-surface font-semibold">Pilot Scope</div>
              <div className="font-body-sm text-body-sm text-on-surface-variant">10-phrase closed-set recognition; out-of-vocabulary rejection unvalidated.</div>
            </div>
          </div>
          <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex items-center gap-space-md border border-surface-container-high/30">
            <div className="w-10 h-10 rounded-lg bg-surface-container-low flex items-center justify-center text-secondary">
              <span className="material-symbols-outlined text-[22px]">privacy_tip</span>
            </div>
            <div>
              <div className="font-headline-sm text-headline-sm text-on-surface font-semibold">Camera &amp; Privacy</div>
              <div className="font-body-sm text-body-sm text-on-surface-variant">Camera activates only on click; temporary uploads are deleted immediately.</div>
            </div>
          </div>
          <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex items-center gap-space-md border border-surface-container-high/30">
            <div className="w-10 h-10 rounded-lg bg-surface-container-low flex items-center justify-center text-tertiary-container">
              <span className="material-symbols-outlined text-[22px]">volume_up</span>
            </div>
            <div>
              <div className="font-headline-sm text-headline-sm text-on-surface font-semibold">Speech &amp; 3D Avatar</div>
              <div className="font-body-sm text-body-sm text-on-surface-variant">Local MMS-TTS + browser speechSynthesis; 3D viewer ready (0 approved ISL phrases).</div>
            </div>
          </div>
        </div>

      </div>
    </div>
  );
}
