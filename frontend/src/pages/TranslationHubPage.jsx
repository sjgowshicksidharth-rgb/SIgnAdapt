import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth0 } from '@auth0/auth0-react';
import SampleDataBadge from '../components/ui/SampleDataBadge';
import { getModelsStatus, processText } from '../services/textService';
import { recognizeSign } from '../services/signService';
import { transcribeVoice } from '../services/voiceService';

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

  const [statusState, setStatusState] = useState({
    loading: true,
    online: false,
    models: null,
    error: '',
  });

  const fileInputRef = useRef(null);
  const audioInputRef = useRef(null);
  const activeControllerRef = useRef(null);
  const requestSeqRef = useRef(0);

  const tokenGetter = isAuthenticated ? getAccessTokenSilently : null;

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

  // Cancel any active modality request when switching modes or unmounting
  useEffect(() => {
    cancelInFlightRequest();
    setErrorMessage('');
    setWarnings([]);
    return () => {
      cancelInFlightRequest();
    };
  }, [mode, cancelInFlightRequest]);

  // Fetch truthful backend service & model readiness on mount
  const loadBackendStatus = useCallback(async () => {
    const controller = new AbortController();
    setStatusState((prev) => ({ ...prev, loading: true, error: '' }));
    try {
      const models = await getModelsStatus({ signal: controller.signal, timeoutMs: 5000 });
      setStatusState({
        loading: false,
        online: true,
        models,
        error: '',
      });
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

  // Browser speechSynthesis (PRD FR-06)
  const speakText = useCallback((textValue) => {
    const textToSpeak = (textValue || '').trim();
    if (!textToSpeak) {
      setErrorMessage('Enter or process text before using speech synthesis.');
      return;
    }
    if (!('speechSynthesis' in window)) {
      setErrorMessage('Browser speechSynthesis is not supported in this browser, and server TTS is unavailable.');
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(textToSpeak);
    utterance.lang = 'en-IN';
    utterance.onstart = () => setSpeechSpeaking(true);
    utterance.onend = () => setSpeechSpeaking(false);
    utterance.onerror = () => setSpeechSpeaking(false);
    window.speechSynthesis.speak(utterance);
  }, []);

  const handleTextSubmit = async () => {
    cancelInFlightRequest();
    const seq = requestSeqRef.current;
    const controller = new AbortController();
    activeControllerRef.current = controller;

    setIsSubmitting(true);
    setErrorMessage('');
    setWarnings([]);

    try {
      const result = await processText(
        {
          text: inputText,
          sourceLanguage: 'en',
          requestedAction: mode === 'text-to-sign' ? 'text-to-sign' : 'text-to-speech',
        },
        {
          signal: controller.signal,
          getAccessTokenSilently: tokenGetter,
        }
      );

      // Ignore stale response if mode changed or a newer request started
      if (seq !== requestSeqRef.current) return;

      setOutputText(result.processed_text);
      setOutputMeta({
        authMode: result.auth_mode,
        requestedAction: result.requested_action,
        requestId: result.request_id,
      });
      setWarnings(result.warnings || []);

      if (mode === 'text-to-speech') {
        speakText(result.processed_text);
      }
    } catch (err) {
      if (seq !== requestSeqRef.current || err.isCancelled) return;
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
    if (!file) return;

    cancelInFlightRequest();
    const seq = requestSeqRef.current;
    const controller = new AbortController();
    activeControllerRef.current = controller;

    setIsSubmitting(true);
    setErrorMessage('');
    setWarnings([]);

    try {
      const result = await recognizeSign(file, {
        signal: controller.signal,
        getAccessTokenSilently: tokenGetter,
      });
      if (seq !== requestSeqRef.current) return;
      setOutputText(result?.text || '');
    } catch (err) {
      if (seq !== requestSeqRef.current || err.isCancelled) return;
      setErrorMessage(
        err.message || 'Sign recognition service is currently unavailable.'
      );
    } finally {
      if (seq === requestSeqRef.current) {
        activeControllerRef.current = null;
        setIsSubmitting(false);
      }
      e.target.value = '';
    }
  };

  const handleVoiceFileUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    cancelInFlightRequest();
    const seq = requestSeqRef.current;
    const controller = new AbortController();
    activeControllerRef.current = controller;

    setIsSubmitting(true);
    setErrorMessage('');
    setWarnings([]);

    try {
      const result = await transcribeVoice(file, {
        signal: controller.signal,
        getAccessTokenSilently: tokenGetter,
      });
      if (seq !== requestSeqRef.current) return;
      setOutputText(result?.text || '');
    } catch (err) {
      if (seq !== requestSeqRef.current || err.isCancelled) return;
      setErrorMessage(
        err.message || 'Speech-to-text (ASR) service is currently unavailable.'
      );
    } finally {
      if (seq === requestSeqRef.current) {
        activeControllerRef.current = null;
        setIsSubmitting(false);
      }
      e.target.value = '';
    }
  };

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
    return {
      dotClass: 'bg-[#059669]',
      label: 'Text API Ready • ML Models Pending',
    };
  })();

  const avatarAvailable = Boolean(statusState.models?.avatar?.available);
  const recognitionAvailable = Boolean(statusState.models?.recognition?.available);
  const asrAvailable = Boolean(statusState.models?.asr?.available);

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

            <div className="flex-1 flex flex-col items-center justify-center text-center my-auto py-space-xl relative z-10 w-full">
              {mode === 'sign-to-text' && (
                <>
                  <div className="w-20 h-20 rounded-2xl bg-surface-container-low flex items-center justify-center text-primary-container shadow-sm mb-space-lg">
                    <span className="material-symbols-outlined text-[42px]">photo_camera</span>
                  </div>
                  <h2 className="font-headline-md text-headline-md text-on-surface mb-space-xs font-bold">
                    ISL Sign Recognition {recognitionAvailable ? 'Ready' : 'Unavailable'}
                  </h2>
                  <p className="font-body-md text-body-md text-on-surface-variant max-w-sm mb-space-xl">
                    {statusState.models?.recognition?.message ||
                      'ISL sign recognition model is not yet trained or loaded. Video uploads will report service availability.'}
                  </p>

                  <div className="flex flex-wrap items-center justify-center gap-space-md w-full">
                    <button
                      className="flex items-center gap-space-sm bg-surface-container text-on-surface-variant font-headline-sm text-headline-sm px-space-lg py-3 rounded-lg cursor-not-allowed opacity-75"
                      type="button"
                      disabled={!recognitionAvailable}
                      title="Live camera sign recognition is not yet available"
                    >
                      <span className="material-symbols-outlined text-[20px]">videocam_off</span>
                      <span>Camera Recognition Unavailable</span>
                    </button>

                    <button
                      className="flex items-center gap-space-sm bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-space-lg py-3 rounded-lg shadow-sm transition-all active:scale-95 disabled:opacity-60"
                      type="button"
                      disabled={isSubmitting}
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <span className="material-symbols-outlined text-[20px] text-primary">cloud_upload</span>
                      <span>{isSubmitting ? 'Checking...' : 'Test Video Upload'}</span>
                    </button>
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept="video/mp4,video/quicktime,video/x-msvideo"
                      className="hidden"
                      onChange={handleSignFileUpload}
                    />
                  </div>
                </>
              )}

              {mode === 'speech-to-text' && (
                <>
                  <div className="w-20 h-20 rounded-2xl bg-surface-container-low flex items-center justify-center text-[#059669] shadow-sm mb-space-lg">
                    <span className="material-symbols-outlined text-[42px]">mic</span>
                  </div>
                  <h2 className="font-headline-md text-headline-md text-on-surface mb-space-xs font-bold">
                    Speech Recognition {asrAvailable ? 'Ready' : 'Unavailable'}
                  </h2>
                  <p className="font-body-md text-body-md text-on-surface-variant max-w-sm mb-space-xl">
                    {statusState.models?.asr?.message ||
                      'Live speech-to-text (ASR) provider is not yet configured. Audio uploads will report service availability.'}
                  </p>
                  <div className="flex flex-wrap items-center justify-center gap-space-md w-full">
                    <button
                      className="flex items-center gap-space-sm bg-surface-container text-on-surface-variant font-headline-sm text-headline-sm px-space-lg py-3 rounded-lg cursor-not-allowed opacity-75"
                      type="button"
                      disabled={!asrAvailable}
                      title="Live microphone ASR is not yet available"
                    >
                      <span className="material-symbols-outlined text-[20px]">mic_off</span>
                      <span>Live ASR Unavailable</span>
                    </button>

                    <button
                      className="flex items-center gap-space-sm bg-surface-container-low hover:bg-surface-container text-on-surface font-headline-sm text-headline-sm px-space-lg py-3 rounded-lg shadow-sm transition-all active:scale-95 disabled:opacity-60"
                      type="button"
                      disabled={isSubmitting}
                      onClick={() => audioInputRef.current?.click()}
                    >
                      <span className="material-symbols-outlined text-[20px] text-primary">upload_file</span>
                      <span>{isSubmitting ? 'Checking...' : 'Test Audio Upload'}</span>
                    </button>
                    <input
                      ref={audioInputRef}
                      type="file"
                      accept="audio/*"
                      className="hidden"
                      onChange={handleVoiceFileUpload}
                    />
                  </div>
                </>
              )}

              {(mode === 'text-to-speech' || mode === 'text-to-sign') && (
                <div className="w-full text-left">
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2">
                      <span className="material-symbols-outlined text-primary text-[20px]">edit_note</span>
                      <label htmlFor="textInput" className="font-headline-sm text-headline-sm text-on-surface font-semibold">
                        Enter English Text (PRD FR-01)
                      </label>
                    </div>
                    <span className="font-label-sm text-label-sm text-on-surface-variant">
                      {inputText.length}/2000
                    </span>
                  </div>
                  <textarea
                    id="textInput"
                    rows={4}
                    maxLength={2000}
                    value={inputText}
                    onChange={(e) => setInputText(e.target.value)}
                    placeholder="Type English text (e.g., I do not need 2 tickets?) to validate and process..."
                    className="w-full p-space-md rounded-xl border border-surface-container-high bg-surface text-on-surface text-body-md outline-none focus:ring-2 focus:ring-primary/40 focus:border-primary transition"
                  />
                  <div className="flex justify-end gap-2 mt-3">
                    <button
                      type="button"
                      disabled={isSubmitting}
                      onClick={handleTextSubmit}
                      className="px-space-lg py-2.5 rounded-lg bg-primary-container hover:bg-primary text-on-primary font-headline-sm text-headline-sm shadow-sm transition-all disabled:opacity-60"
                    >
                      {isSubmitting
                        ? 'Processing...'
                        : mode === 'text-to-speech'
                        ? 'Process & Speak'
                        : 'Process Text'}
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
                  ? 'Sign model pending • Accepts MP4/MOV/AVI test uploads'
                  : mode === 'speech-to-text'
                  ? 'ASR provider pending • Accepts audio test uploads'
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
                      if (outputText || inputText.trim()) {
                        speakText(outputText || inputText);
                      }
                    }}
                  >
                    <span className="material-symbols-outlined text-[16px]">volume_up</span>
                    <span>Speech</span>
                  </button>
                </div>
              </div>

              {/* Output Transcription Dialogue Banner */}
              <div className="bg-surface-container-low rounded-lg p-space-md flex items-center justify-between shadow-sm mb-space-lg transition-colors border border-surface-container-high/30">
                <div className="flex items-center gap-space-md min-w-0 pr-2">
                  <div className="w-8 h-8 rounded-lg bg-surface-container-lowest flex items-center justify-center text-primary-container shadow-sm shrink-0">
                    <span className="material-symbols-outlined text-[18px]">translate</span>
                  </div>
                  <p className="font-headline-sm text-headline-sm text-on-surface font-semibold break-words">
                    {outputText || 'No processed output yet. Submit English text to see the backend response.'}
                  </p>
                </div>
                <button
                  className={`w-9 h-9 rounded-lg bg-surface-container-lowest hover:bg-primary-container hover:text-on-primary text-primary flex items-center justify-center transition-all shadow-sm shrink-0 ${
                    speechSpeaking ? 'scale-110 bg-primary-container text-on-primary' : ''
                  }`}
                  type="button"
                  onClick={() => speakText(outputText || inputText)}
                  title="Pronounce output via browser speechSynthesis"
                  aria-label="Pronounce output"
                >
                  <span className="material-symbols-outlined text-[20px]">volume_up</span>
                </button>
              </div>
            </div>

            {/* ISL Sign Demonstration Preview Area */}
            <div className="flex-1 flex flex-col justify-end bg-surface-container rounded-xl overflow-hidden relative shadow-sm min-h-[260px] border border-surface-container-high/30">
              <div className="relative w-full h-full min-h-[220px] flex items-center justify-center overflow-hidden">
                <img
                  className="w-full h-full object-cover object-top select-none opacity-60"
                  alt="Sample ISL reference illustration (avatar generation unavailable)"
                  src="https://lh3.googleusercontent.com/aida-public/AB6AXuDGkcFWWmPS0Jh2kZG8eaYLCCbY7q2pi1wIGES34OyfWDYsG2-ws25CxAAxOmASqNomV1sd1v7z12kn7zNL2o277ZXq0TaeMYTZW6ePwYBQtuLrp-KUmSbiZ9qnjZ3Q9ragBGOMVWlLi84hpeXflSJIXvMEr_Ea8Wgagbv8Y0TUcfEJX72BDPM172NqschJ9paZ-M5bhRpiELFGyRes_DNliYq94htiZYPR73sng_s"
                />
                <div className="absolute top-3 left-3 flex items-center gap-2">
                  <SampleDataBadge label="Sample Visual • Avatar Unavailable" />
                </div>
                <div className="absolute inset-x-4 bottom-4 bg-surface-container-lowest/95 backdrop-blur-sm rounded-lg p-3 border border-surface-container-high/50 shadow-sm">
                  <p className="font-body-sm text-body-sm text-on-surface font-medium">
                    {statusState.models?.avatar?.message ||
                      'ISL avatar animation assets and generation pipeline are not yet connected.'}
                  </p>
                </div>
              </div>

              {/* Bottom Action Bar */}
              <div className="p-space-md bg-surface-container-lowest flex items-center justify-between border-t border-surface-container-high/40">
                <div className="flex items-center gap-space-sm text-on-surface-variant font-label-md text-label-md">
                  <span className="material-symbols-outlined text-[18px] text-outline">info</span>
                  <span>{avatarAvailable ? 'Avatar Ready' : 'Avatar Output Unavailable'}</span>
                </div>
                <button
                  className="flex items-center gap-space-sm bg-surface-container text-on-surface-variant font-headline-sm text-headline-sm px-space-lg py-2 rounded-lg cursor-not-allowed opacity-75"
                  type="button"
                  disabled={!avatarAvailable}
                >
                  <span className="material-symbols-outlined text-[18px]">play_disabled</span>
                  <span>Play Sign (Unavailable)</span>
                </button>
              </div>
            </div>

          </div>
        </div>

        {/* Quick Assistive Guidance Strip */}
        <div className="w-full grid grid-cols-1 md:grid-cols-3 gap-space-md pt-space-xs">
          <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex items-center gap-space-md border border-surface-container-high/30">
            <div className="w-10 h-10 rounded-lg bg-surface-container-low flex items-center justify-center text-primary">
              <span className="material-symbols-outlined text-[22px]">lightbulb</span>
            </div>
            <div>
              <div className="font-headline-sm text-headline-sm text-on-surface font-semibold">Lighting Tip</div>
              <div className="font-body-sm text-body-sm text-on-surface-variant">Keep foreground hands brightly lit with high contrast backdrop.</div>
            </div>
          </div>
          <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex items-center gap-space-md border border-surface-container-high/30">
            <div className="w-10 h-10 rounded-lg bg-surface-container-low flex items-center justify-center text-secondary">
              <span className="material-symbols-outlined text-[22px]">translate</span>
            </div>
            <div>
              <div className="font-headline-sm text-headline-sm text-on-surface font-semibold">Language Scope</div>
              <div className="font-body-sm text-body-sm text-on-surface-variant">English text processing active; ISL recognition &amp; translation models pending.</div>
            </div>
          </div>
          <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex items-center gap-space-md border border-surface-container-high/30">
            <div className="w-10 h-10 rounded-lg bg-surface-container-low flex items-center justify-center text-tertiary-container">
              <span className="material-symbols-outlined text-[22px]">volume_up</span>
            </div>
            <div>
              <div className="font-headline-sm text-headline-sm text-on-surface font-semibold">Speech Fallback</div>
              <div className="font-body-sm text-body-sm text-on-surface-variant">Browser speechSynthesis used for English TTS; server ASR/TTS unavailable.</div>
            </div>
          </div>
        </div>

      </div>
    </div>
  );
}
