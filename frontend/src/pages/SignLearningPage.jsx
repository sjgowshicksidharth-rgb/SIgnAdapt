import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth0 } from '@auth0/auth0-react';
import AvatarViewer from '../components/AvatarViewer';
import { API_BASE_URL } from '../services/api';
import { getLearningResources } from '../services/learningService';
import { createEmptyProgress, loadProgress, setLessonCompletion } from '../services/progressService';

const CAPTION_LANGS = [
  { code: 'en', label: 'English' },
  { code: 'ta', label: 'தமிழ்' },
  { code: 'te', label: 'తెలుగు' },
  { code: 'kn', label: 'ಕನ್ನಡ' },
  { code: 'ml', label: 'മലയാളം' },
  { code: 'hi', label: 'हिन्दी' },
];

export default function SignLearningPage() {
  const navigate = useNavigate();
  const { isAuthenticated, getAccessTokenSilently } = useAuth0();
  const tokenGetter = isAuthenticated ? getAccessTokenSilently : null;

  const [tab, setTab] = useState('reviewed'); // 'reviewed' | 'review_workflow'
  const [catalog, setCatalog] = useState({
    loading: true,
    error: '',
    reviewed_count: 0,
    review_workflow_count: 0,
    reviewed_resources: [],
    review_workflow_items: [],
  });
  const [progress, setProgress] = useState(createEmptyProgress(isAuthenticated ? 'authenticated' : 'guest'));
  const [selectedId, setSelectedId] = useState('');
  const [captionLang, setCaptionLang] = useState('en');
  const [playbackSpeed, setPlaybackSpeed] = useState(1);
  const [videoError, setVideoError] = useState('');
  const [avatarPlaying, setAvatarPlaying] = useState(false);
  const [avatarReplayKey, setAvatarReplayKey] = useState(0);
  const [statusMessage, setStatusMessage] = useState('');
  const videoRef = useRef(null);

  const loadData = useCallback(async () => {
    setCatalog((c) => ({ ...c, loading: true, error: '' }));
    try {
      const [resources, userProg] = await Promise.all([
        getLearningResources({ getAccessTokenSilently: tokenGetter }),
        loadProgress({ isAuthenticated, getAccessTokenSilently: tokenGetter }),
      ]);
      setCatalog({
        loading: false,
        error: '',
        reviewed_count: resources.reviewed_count || 0,
        review_workflow_count: resources.review_workflow_count || 0,
        reviewed_resources: resources.reviewed_resources || [],
        review_workflow_items: resources.review_workflow_items || [],
      });
      setProgress(userProg || createEmptyProgress(isAuthenticated ? 'authenticated' : 'guest'));
      const firstReviewed = resources.reviewed_resources?.[0]?.phrase_id || '';
      setSelectedId((prev) => prev || firstReviewed);
    } catch (err) {
      setCatalog((c) => ({
        ...c,
        loading: false,
        error: err?.message || 'Unable to load learning resources from the backend.',
      }));
    }
  }, [isAuthenticated, tokenGetter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const activeList = tab === 'reviewed' ? catalog.reviewed_resources : catalog.review_workflow_items;
  const selectedItem = activeList.find((item) => item.phrase_id === selectedId) || activeList[0] || null;

  useEffect(() => {
    setVideoError('');
    setAvatarPlaying(false);
    if (videoRef.current) {
      videoRef.current.playbackRate = playbackSpeed;
    }
  }, [selectedItem?.phrase_id, tab, playbackSpeed]);

  const preferAvatar = Boolean(progress.preferences?.prefer_avatar);
  const captionsEnabled = progress.preferences?.captions_enabled !== false;
  const reducedMotion = Boolean(progress.preferences?.reduced_motion);
  const useReviewedAvatar = Boolean(preferAvatar && selectedItem?.avatar_validated && selectedItem?.avatar_plan);
  const isCompleted = Boolean(
    selectedItem?.is_reviewed_lesson && progress.completed_lessons?.includes(selectedItem.phrase_id)
  );

  const captionObj = selectedItem?.captions?.[captionLang] || selectedItem?.captions?.en || null;

  const handleToggleCompleted = async () => {
    if (!selectedItem || !selectedItem.is_reviewed_lesson) return;
    try {
      const updated = await setLessonCompletion(
        { phrase_id: selectedItem.phrase_id, completed: !isCompleted },
        { isAuthenticated, getAccessTokenSilently: tokenGetter }
      );
      setProgress(updated);
      setStatusMessage(
        !isCompleted
          ? `Marked "${selectedItem.meaning}" as completed.`
          : `Removed completion mark for "${selectedItem.meaning}".`
      );
    } catch (err) {
      setStatusMessage(err?.message || 'Could not update lesson completion.');
    }
  };

  return (
    <div className={`flex flex-col w-full gap-space-lg max-w-7xl mx-auto ${reducedMotion ? 'motion-reduce' : ''}`}>
      {/* Title & Tab Switcher */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-space-md pt-space-xs">
        <div className="flex flex-col">
          <h1 className="font-headline-lg text-headline-lg text-on-surface tracking-tight">Sign Learning</h1>
          <p className="font-body-md text-body-md text-outline">
            Only ISL-reviewed lessons appear in the learner catalog. Dataset examples awaiting review remain separated.
          </p>
        </div>

        <div
          className="inline-flex items-center p-1 rounded-full bg-surface-container shadow-sm self-start sm:self-auto border border-surface-variant/30"
          role="tablist"
          aria-label="Learning resource views"
        >
          <button
            role="tab"
            aria-selected={tab === 'reviewed'}
            type="button"
            onClick={() => {
              setTab('reviewed');
              setSelectedId(catalog.reviewed_resources?.[0]?.phrase_id || '');
            }}
            className={`px-space-md py-1.5 rounded-full font-headline-sm text-headline-sm transition-colors motion-reduce:transition-none focus:outline-none focus:ring-2 focus:ring-primary ${
              tab === 'reviewed'
                ? 'bg-primary-container text-on-primary shadow-sm'
                : 'text-on-surface-variant hover:text-on-surface'
            }`}
          >
            Reviewed Lessons ({catalog.reviewed_count})
          </button>
          <button
            role="tab"
            aria-selected={tab === 'review_workflow'}
            type="button"
            onClick={() => {
              setTab('review_workflow');
              setSelectedId(catalog.review_workflow_items?.[0]?.phrase_id || '');
            }}
            className={`px-space-md py-1.5 rounded-full font-headline-sm text-headline-sm transition-colors motion-reduce:transition-none focus:outline-none focus:ring-2 focus:ring-primary ${
              tab === 'review_workflow'
                ? 'bg-primary-container text-on-primary shadow-sm'
                : 'text-on-surface-variant hover:text-on-surface'
            }`}
          >
            Local Review Workflow ({catalog.review_workflow_count})
          </button>
        </div>
      </div>

      {statusMessage && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-xl bg-surface-container-low border border-surface-container-high px-4 py-2.5 text-body-sm text-on-surface"
        >
          {statusMessage}
        </div>
      )}

      {catalog.loading ? (
        <div role="status" className="rounded-xl bg-surface-container-lowest p-8 text-center text-body-md text-on-surface-variant border border-surface-container-high/40">
          Loading learning catalog…
        </div>
      ) : catalog.error ? (
        <div role="alert" className="rounded-xl bg-error/10 p-6 text-body-md text-error border border-error/30 flex items-center justify-between gap-4">
          <span>{catalog.error}</span>
          <button
            type="button"
            onClick={loadData}
            className="px-4 py-1.5 rounded-lg bg-surface-container-lowest text-on-surface border border-surface-container-high text-label-md font-semibold"
          >
            Retry
          </button>
        </div>
      ) : activeList.length === 0 ? (
        /* Honest empty state for reviewed lessons */
        <div className="rounded-xl bg-surface-container-lowest p-10 text-center border border-surface-container-high/40 shadow-sm space-y-4">
          <span className="material-symbols-outlined text-[44px] text-outline" aria-hidden="true">
            menu_book
          </span>
          <h2 className="font-headline-sm text-headline-sm text-on-surface font-bold">
            {tab === 'reviewed'
              ? 'No reviewed ISL lessons are published yet'
              : 'No local review-workflow items available'}
          </h2>
          <p className="font-body-md text-body-md text-on-surface-variant max-w-xl mx-auto">
            {tab === 'reviewed'
              ? 'Pilot phrases from the ISL-CSLRT corpus are currently awaiting ISL-fluent human review and are intentionally excluded from learner lessons. You can inspect them inside the separate Local Review Workflow tab.'
              : 'Ensure SIGNADAPT_DATASET_ROOT and pilot_catalog.json are configured on the backend to inspect dataset examples awaiting review.'}
          </p>
          {tab === 'reviewed' && catalog.review_workflow_count > 0 && (
            <button
              type="button"
              onClick={() => {
                setTab('review_workflow');
                setSelectedId(catalog.review_workflow_items?.[0]?.phrase_id || '');
              }}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold shadow-sm hover:bg-primary-container transition-colors motion-reduce:transition-none focus:outline-none focus:ring-2 focus:ring-primary"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                rate_review
              </span>
              <span>Open Local Review Workflow ({catalog.review_workflow_count} awaiting review)</span>
            </button>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-lg items-start">
          {/* Left: Media Player / Reviewed Avatar */}
          <div className="lg:col-span-7 flex flex-col gap-space-md">
            <div className="rounded-xl overflow-hidden bg-surface-container-lowest shadow-md border border-surface-container-high/40">
              {tab === 'review_workflow' && (
                <div className="px-4 py-2 bg-[#b45309]/10 border-b border-[#b45309]/25 text-[12px] font-semibold text-[#b45309]">
                  Local Review Workflow — Dataset example · awaiting ISL review (not a published lesson)
                </div>
              )}

              {selectedItem && (
                <div className="relative w-full min-h-[280px] bg-black flex items-center justify-center">
                  {useReviewedAvatar ? (
                    <div className="w-full h-[320px] bg-surface-container">
                      <AvatarViewer
                        plan={selectedItem.avatar_plan}
                        playing={avatarPlaying}
                        speed={playbackSpeed}
                        replayKey={avatarReplayKey}
                        onEnded={() => setAvatarPlaying(false)}
                        onError={(msg) => setVideoError(msg)}
                      />
                    </div>
                  ) : selectedItem.asset_available && selectedItem.media_url && !videoError ? (
                    <video
                      ref={videoRef}
                      key={selectedItem.clip_id}
                      src={`${API_BASE_URL}${selectedItem.media_url}`}
                      controls
                      playsInline
                      preload="metadata"
                      className="w-full max-h-[360px] object-contain"
                      onLoadedMetadata={(e) => {
                        e.currentTarget.playbackRate = playbackSpeed;
                      }}
                      onError={() => setVideoError('Unable to stream the reference media file from the backend.')}
                    >
                      Your browser does not support HTML5 video playback.
                    </video>
                  ) : (
                    <div role="alert" className="p-8 text-center text-sm text-white/90 max-w-md space-y-2">
                      <span className="material-symbols-outlined text-[36px] text-amber-400" aria-hidden="true">
                        broken_image
                      </span>
                      <p className="font-semibold">Media asset unavailable</p>
                      <p className="text-white/75">
                        {videoError || selectedItem.asset_error || 'The media file for this entry could not be found.'}
                      </p>
                    </div>
                  )}
                </div>
              )}

              {/* Captions & Controls */}
              {selectedItem && (
                <div className="p-space-md bg-surface-container-lowest space-y-3 border-t border-surface-container-high/40">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h2 className="font-headline-sm text-headline-sm text-on-surface font-bold">
                        {selectedItem.meaning}
                      </h2>
                      <p className="text-body-sm text-on-surface-variant">
                        Source: {selectedItem.source_attribution}
                      </p>
                    </div>
                    <span className="px-2.5 py-0.5 rounded-full text-label-sm font-semibold bg-surface-container text-on-surface-variant">
                      {useReviewedAvatar ? 'Reviewed 3D Avatar' : 'Human Reference Video'}
                    </span>
                  </div>

                  {captionsEnabled && (
                    <div className="rounded-lg bg-surface-container-low p-3 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <label htmlFor="captionLangSelect" className="text-label-sm font-semibold text-on-surface-variant">
                          Caption Language
                        </label>
                        <select
                          id="captionLangSelect"
                          value={captionLang}
                          onChange={(e) => setCaptionLang(e.target.value)}
                          className="rounded-md border border-surface-container-high bg-surface px-2 py-1 text-label-sm text-on-surface"
                        >
                          {CAPTION_LANGS.map((l) => (
                            <option key={l.code} value={l.code}>
                              {l.label} ({l.code})
                            </option>
                          ))}
                        </select>
                      </div>
                      <p className="font-body-md text-body-md text-on-surface font-medium" aria-live="polite">
                        {captionObj ? captionObj.text : selectedItem.meaning}
                      </p>
                      {captionObj && captionLang !== 'en' && (
                        <p className="text-[11px] text-outline">
                          Caption status: {captionObj.review_status}
                        </p>
                      )}
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                    <div className="flex items-center gap-2">
                      <label htmlFor="learnSpeed" className="text-label-sm text-on-surface-variant">
                        Speed
                      </label>
                      <select
                        id="learnSpeed"
                        value={playbackSpeed}
                        onChange={(e) => setPlaybackSpeed(Number(e.target.value))}
                        className="rounded-md border border-surface-container-high bg-surface px-2 py-1 text-label-sm text-on-surface"
                      >
                        <option value={0.5}>0.5x</option>
                        <option value={0.75}>0.75x</option>
                        <option value={1}>1.0x</option>
                        <option value={1.25}>1.25x</option>
                      </select>
                      {useReviewedAvatar && (
                        <>
                          <button
                            type="button"
                            onClick={() => setAvatarPlaying((p) => !p)}
                            className="px-3 py-1 rounded-md bg-primary text-on-primary text-label-sm font-semibold"
                          >
                            {avatarPlaying ? 'Pause' : 'Play'}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setAvatarPlaying(true);
                              setAvatarReplayKey((k) => k + 1);
                            }}
                            className="px-3 py-1 rounded-md bg-surface-container-low text-on-surface text-label-sm font-semibold"
                          >
                            Replay
                          </button>
                        </>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {selectedItem.is_reviewed_lesson && (
                        <button
                          type="button"
                          onClick={handleToggleCompleted}
                          className={`px-3.5 py-1.5 rounded-lg text-label-md font-semibold transition-colors motion-reduce:transition-none focus:outline-none focus:ring-2 focus:ring-primary ${
                            isCompleted
                              ? 'bg-[#059669]/15 text-[#059669] border border-[#059669]/30'
                              : 'bg-surface-container-low text-on-surface hover:bg-surface-container border border-surface-container-high'
                          }`}
                        >
                          {isCompleted ? 'Completed' : 'Mark Completed'}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() =>
                          navigate(`/practice?phrase=${encodeURIComponent(selectedItem.phrase_id)}`)
                        }
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-primary text-on-primary text-label-md font-semibold hover:bg-primary-container transition-colors motion-reduce:transition-none focus:outline-none focus:ring-2 focus:ring-primary"
                      >
                        <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                          videocam
                        </span>
                        <span>Practice</span>
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Right: Phrase List */}
          <div className="lg:col-span-5 bg-surface-container-lowest rounded-xl p-space-md shadow-sm border border-surface-container-high/40 space-y-3">
            <div className="flex items-center justify-between px-1">
              <h2 className="font-headline-sm text-headline-sm font-bold text-on-surface">
                {tab === 'reviewed' ? 'Reviewed Lessons' : 'Awaiting ISL Review'}
              </h2>
              <span className="text-label-sm text-on-surface-variant">
                {activeList.length} item{activeList.length === 1 ? '' : 's'}
              </span>
            </div>

            <ul className="space-y-2 max-h-[460px] overflow-y-auto pr-1" role="list">
              {activeList.map((item) => {
                const selected = selectedItem?.phrase_id === item.phrase_id;
                const done = item.is_reviewed_lesson && progress.completed_lessons?.includes(item.phrase_id);
                return (
                  <li key={item.phrase_id}>
                    <button
                      type="button"
                      onClick={() => setSelectedId(item.phrase_id)}
                      aria-current={selected ? 'true' : undefined}
                      className={`w-full text-left rounded-lg p-3 border transition-colors motion-reduce:transition-none focus:outline-none focus:ring-2 focus:ring-primary ${
                        selected
                          ? 'bg-primary/10 border-primary/40 text-on-surface'
                          : 'bg-surface-container-low/60 border-transparent hover:bg-surface-container-low text-on-surface'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-label-md text-label-md font-semibold">{item.meaning}</span>
                        <span className="text-[11px] font-medium text-outline">
                          {done
                            ? 'Completed'
                            : item.is_reviewed_lesson
                            ? 'Reviewed'
                            : 'Awaiting review'}
                        </span>
                      </div>
                      <div className="text-[11px] text-on-surface-variant mt-0.5 flex flex-wrap gap-2">
                        <span>{item.asset_available ? 'Video ready' : 'Asset missing'}</span>
                        {item.avatar_validated && <span>• Reviewed 3D avatar</span>}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
