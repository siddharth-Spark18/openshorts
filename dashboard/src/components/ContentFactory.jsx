import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, CheckCircle2, Clapperboard, Film, FolderOpen, LayoutGrid, ListVideo, Plus, Search, Settings2, Sparkles, Youtube } from 'lucide-react';
import { apiJson } from '../lib/api';

const types = { gaming_clips: 'Gaming highlights', workplace_skits: 'Workplace skits', mystery_stories: 'Fictional mysteries', custom_stories: 'Custom stories' };
const visualPresets = ['Cinematic illustration', 'Warm watercolor', 'Colorful cartoon', 'Graphic novel', 'Soft storybook'];

function VisualPreset({ direction, setDirection, id }) {
  const current = direction.match(/^Visual style: (.+)$/m)?.[1] || '';
  function choose(value) {
    const remaining = direction.replace(/^Visual style: .+\n?/m, '').trim();
    setDirection(value ? `Visual style: ${value}\n${remaining}`.trim() : remaining);
  }
  return <div className="space-y-2"><label className="block text-sm text-ink" htmlFor={id}>Artwork theme</label>
    <select id={id} className="input-field w-full" value={visualPresets.includes(current) ? current : ''} onChange={e => choose(e.target.value)}>
      <option value="">Describe in creative direction</option>
      {visualPresets.map(preset => <option key={preset} value={preset}>{preset}</option>)}
    </select><p className="text-sm text-muted">The selected theme is saved in your creative direction and guides future artwork.</p></div>;
}
const statuses = { needs_review: 'Needs review', approved: 'Approved', rejected: 'Rejected' };
const googleVoiceNames = {
  'English (US)': { 'en-US-Neural2-F': 'US Female F', 'en-US-Neural2-D': 'US Male D', 'en-US-Neural2-C': 'US Female C', 'en-US-Neural2-J': 'US Male J' },
  'Hindi (IN)': { 'hi-IN-Neural2-A': 'Hindi Female A', 'hi-IN-Neural2-B': 'Hindi Male B', 'hi-IN-Neural2-C': 'Hindi Male C', 'hi-IN-Neural2-D': 'Hindi Female D' },
};
const kokoroVoiceNames = {
  'American · feminine': { af_alloy: 'Alloy', af_aoede: 'Aoede', af_bella: 'Bella', af_heart: 'Heart', af_jessica: 'Jessica', af_kore: 'Kore', af_nicole: 'Nicole', af_nova: 'Nova', af_river: 'River', af_sarah: 'Sarah', af_sky: 'Sky' },
  'American · masculine': { am_adam: 'Adam', am_echo: 'Echo', am_eric: 'Eric', am_fenrir: 'Fenrir', am_liam: 'Liam', am_michael: 'Michael', am_onyx: 'Onyx', am_puck: 'Puck', am_santa: 'Santa' },
  'British · feminine': { bf_alice: 'Alice', bf_emma: 'Emma', bf_isabella: 'Isabella', bf_lily: 'Lily' },
  'British · masculine': { bm_daniel: 'Daniel', bm_fable: 'Fable', bm_george: 'George', bm_lewis: 'Lewis' },
};
const sceneOptions = [
  ['auto', 'Auto from story & direction'],
  ['office', 'Office desk'],
  ['break_room', 'Cafe / break room'],
  ['hallway', 'Hallway / lobby'],
  ['living_room', 'Living room / home'],
  ['outdoor', 'Park / outdoor street'],
  ['mystery', 'Moody mystery room'],
  ['studio', 'Creator / podcast studio'],
];
const presentationOptions = [['auto', 'Auto from voice'], ['woman', 'Woman'], ['man', 'Man'], ['person', 'Neutral']];
const skinOptions = ['ivory', 'fair', 'warm', 'tan', 'medium', 'deep'];
const hairStyleOptions = [['short_part', 'Short parted'], ['long_wavy', 'Long wavy'], ['bob', 'Bob cut'], ['ponytail', 'Ponytail'], ['curly', 'Curly'], ['fade', 'Fade'], ['bun', 'Bun']];
const hairColorOptions = ['black', 'espresso', 'chestnut', 'auburn', 'blonde', 'silver'];
const outfitStyleOptions = [['polo', 'Collared polo'], ['blazer', 'Blazer'], ['sweater', 'Sweater'], ['tshirt', 'T-shirt'], ['kurta', 'Kurta'], ['hoodie', 'Hoodie']];
const outfitColorOptions = ['teal', 'terracotta', 'navy', 'sage', 'plum', 'mustard', 'charcoal', 'crimson'];
const accessoryOptions = [['none', 'None'], ['glasses', 'Glasses'], ['badge', 'ID badge'], ['headset', 'Headset']];
const propOptions = [['auto', 'Auto'], ['laptop', 'Laptop'], ['mug', 'Mug'], ['coffee_cup', 'Coffee cup'], ['clipboard', 'Clipboard'], ['phone', 'Phone'], ['none', 'None']];

const stages = [
  { id: 'ideas', label: 'Ideas' },
  { id: 'scripts', label: 'Scripts' },
  { id: 'videos', label: 'Video review' },
  { id: 'published', label: 'Published' },
];

function storyStage(idea) {
  if (idea.youtube_publication_status === 'published' || idea.instagram_publication_status === 'published') return 'published';
  if (idea.video_ready === 1) return 'videos';
  if (idea.script || idea.status === 'approved') return 'scripts';
  return 'ideas';
}

function storyLabel(idea) {
  if (idea.render_status === 'failed' || idea.schedule_status === 'failed' || idea.instagram_schedule_status === 'failed') return 'Needs attention';
  if (['uncertain', 'uploading', 'preparing'].includes(idea.youtube_publication_status) || ['uncertain', 'uploading', 'preparing'].includes(idea.instagram_publication_status)) return 'Publishing · check status';
  if (idea.render_status === 'processing') return 'Rendering';
  if (storyStage(idea) === 'published') return 'Published';
  if (idea.video_ready === 1) return idea.queue_status === 'approved' ? 'Video approved' : idea.queue_status === 'rejected' ? 'Video rejected' : 'Video needs review';
  if (idea.script) return `Script ${statuses[idea.script_status]?.toLowerCase() || 'needs review'}`;
  return statuses[idea.status] || 'Needs review';
}

function factoryRoute() {
  const params = new URLSearchParams((window.location.hash.split('?')[1] || ''));
  return params.get('tab') === 'factory' ? params.get('project') : null;
}

function factoryView() {
  const params = new URLSearchParams((window.location.hash.split('?')[1] || ''));
  return ['settings', 'voices', 'performance'].includes(params.get('view')) ? params.get('view') : 'drafts';
}

function Retention({ channelId, row }) {
  const [points, setPoints] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  async function load() {
    setLoading(true); setError('');
    try {
      const data = await apiJson(`/api/factory/channels/${channelId}/performance/${row.idea_id}/${row.revision}/retention`);
      setPoints(data.points);
    } catch (e) { setError(e.detail || 'Retention data is unavailable.'); }
    finally { setLoading(false); }
  }
  const maximum = Math.max(1, ...(points || []).map(point => point.ratio));
  const coordinates = (points || []).map(point => `${Math.max(0, Math.min(100, point.position * 100))},${50 - Math.max(0, point.ratio) / maximum * 46}`).join(' ');
  return <div className="mt-4 border-t border-rule pt-4"><button type="button" onClick={load} disabled={loading} className="text-brass text-sm hover:underline">{loading ? 'Loading retention…' : points ? 'Refresh retention' : 'Show audience retention'}</button>
    {error && <p role="alert" className="text-danger text-sm mt-2">{error}</p>}
    {points && points.length === 0 && <p className="text-muted text-sm mt-2">YouTube has not provided retention data for this video yet.</p>}
    {points && points.length > 0 && <div className="mt-3 max-w-xl"><p className="text-xs text-muted">Audience watch ratio · top of chart {Math.round(maximum * 100)}%</p><svg className="w-full h-32 mt-2" viewBox="0 0 100 50" preserveAspectRatio="none" role="img" aria-label="Audience watch ratio across the video"><path d="M0 4V50H100" fill="none" stroke="currentColor" opacity=".25" strokeWidth=".5"/><polyline points={coordinates} fill="none" stroke="#b98b4c" strokeWidth="1.2" vectorEffect="non-scaling-stroke"/></svg><div className="flex justify-between text-xs text-muted"><span>Start</span><span>End</span></div><p className="text-xs text-muted mt-2">Values above 100% can occur when viewers replay a section.</p></div>}
  </div>;
}

export function Performance({ channel }) {
  const channelId = channel.id;
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { setData(await apiJson(`/api/factory/channels/${channelId}/performance`)); }
    catch { setError('Could not load performance. Try again.'); }
    finally { setLoading(false); }
  }, [channelId]);
  useEffect(() => { load(); }, [load]);
  const metric = value => value == null ? '—' : Number(value).toLocaleString();
  return <div className="space-y-5">
    <div className="flex flex-wrap items-start justify-between gap-4"><div><h2 className="font-display text-2xl text-ink">Published performance</h2><p className="text-sm text-muted mt-1">Recent posts published through this project. Metrics are fetched from each platform.</p></div><button type="button" className="btn-ghost px-4 py-2" onClick={load} disabled={loading}>{loading ? 'Loading…' : 'Refresh metrics'}</button></div>
    {channel.connections.youtube.connected && !channel.connections.youtube.analytics_connected && <div className="rounded-xl border border-rule bg-paper2 p-4 text-sm text-muted">Connect YouTube Analytics to see watch time and average percentage watched. Google will ask for permission to read analytics. <a className="text-brass underline" href={`/api/factory/channels/${channelId}/youtube/connect?analytics=true`}>Connect analytics</a></div>}
    {error && <p role="alert" className="text-danger text-sm">{error}</p>}
    {data && Object.values(data.errors).map(message => <p role="alert" className="text-danger text-sm" key={message}>{message}</p>)}
    {data && data.publications.length === 0 && <div className="card p-6 text-muted">No published videos found for this project yet.</div>}
    {data && <div className="space-y-3">{data.publications.map(row => <article className="card p-5" key={`${row.idea_id}-${row.revision}-${row.platform}`}><div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-xs uppercase tracking-wide text-muted">{row.platform === 'youtube' ? 'YouTube' : 'Instagram'}</p><h3 className="text-ink font-medium mt-1">{row.idea}</h3></div><time className="text-xs text-muted">{new Date(row.updated_at).toLocaleDateString()}</time></div><dl className="flex flex-wrap gap-8 mt-4 text-sm">{[['Views', row.metrics?.views], ['Likes', row.metrics?.likes], ['Comments', row.metrics?.comments], ...(row.platform === 'instagram' ? [['Reach', row.metrics?.reach], ['Shares', row.metrics?.shares], ['Saves', row.metrics?.saved]] : []), ...(row.platform === 'youtube' ? [['Watch time (min)', row.metrics?.watch_minutes], ['Avg. view (sec)', row.metrics?.average_seconds], ['Avg. watched (%)', row.metrics?.average_percentage], ['Engaged views', row.metrics?.engaged_views], ['Subscribers gained', row.metrics?.subscribers_gained]] : [])].map(([label, value]) => <div key={label}><dt className="text-muted">{label}</dt><dd className="text-ink font-semibold mt-1">{metric(value)}</dd></div>)}</dl>{Object.entries(row.windows || {}).map(([hours, sample]) => <p key={hours} className="text-sm text-muted mt-2">{hours === '24' ? 'First day' : 'First week'} · {metric(sample.metrics.views)} views · {metric(sample.metrics.average_percentage)}% average watched · {metric(sample.metrics.likes)} likes</p>)}{!row.metrics && <p className="text-xs text-muted mt-3">Metrics unavailable for this post.</p>}{row.platform === 'youtube' && channel.connections.youtube.analytics_connected && <Retention channelId={channelId} row={row}/>}</article>)}</div>}
    <p className="text-xs text-muted">A dash means the platform did not provide that metric. YouTube Analytics can take time to process new videos. Subscribers gained per video counts subscriptions from its watch page; view stayed-to-watch and swiped-away rates in YouTube Studio.</p>
  </div>;
}

function projectUrl(projectId, view = 'drafts') {
  const params = new URLSearchParams({ tab: 'factory' });
  if (projectId) params.set('project', projectId);
  if (projectId && view !== 'drafts') params.set('view', view);
  return `#app?${params.toString()}`;
}

const mithiVoiceNames = { charvi: 'Charvi (female)', ahana: 'Ahana (female)', vaidehi: 'Vaidehi (female)', malini: 'Malini (female)', jahnavi: 'Jahnavi (female)', anirban: 'Anirban (male)', satvik: 'Satvik (male)', nakul: 'Nakul (male)', vasant: 'Vasant (male)', siddhant: 'Siddhant (male)' };

function VoiceSelectOptions({ provider, includeAuto = false }) {
  return <>
    {includeAuto && <option value="">Default for slot</option>}
    {provider === 'mithi'
      ? Object.entries(mithiVoiceNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)
      : provider === 'kokoro'
        ? Object.entries(kokoroVoiceNames).map(([group, voices]) => <optgroup key={group} label={group}>{Object.entries(voices).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</optgroup>)
        : Object.entries(googleVoiceNames).map(([group, voices]) => <optgroup key={group} label={group}>{Object.entries(voices).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</optgroup>)}
  </>;
}

export function VoiceSettings({ channel, busy, save }) {
  const [provider, setProvider] = useState(channel.voice_settings.provider);
  const [voiceOne, setVoiceOne] = useState(channel.voice_settings.voice_one);
  const [voiceTwo, setVoiceTwo] = useState(channel.voice_settings.voice_two);
  const [voiceThree, setVoiceThree] = useState(channel.story_profile?.voice_three || '');
  const [dirty, setDirty] = useState(false);
  const channelIdRef = useRef(channel.id);

  const syncVoices = useCallback(ch => {
    setProvider(ch.voice_settings.provider);
    setVoiceOne(ch.voice_settings.voice_one);
    setVoiceTwo(ch.voice_settings.voice_two);
    setVoiceThree(ch.story_profile?.voice_three || '');
  }, []);

  useEffect(() => {
    if (channel.id !== channelIdRef.current) {
      channelIdRef.current = channel.id;
      syncVoices(channel);
      setDirty(false);
      return;
    }
    if (!dirty) {
      syncVoices(channel);
    }
  }, [channel, dirty, syncVoices]);

  async function handleSubmit(e) {
    e.preventDefault();
    try {
      const response = await save(channel.id, {
        provider,
        voice_one: voiceOne,
        voice_two: voiceTwo,
        voice_three: provider === 'offline' ? '' : voiceThree,
      });
      if (response?.story_profile) {
        setVoiceThree(response.story_profile.voice_three || '');
      }
      setDirty(false);
    } catch {
      // Error banner is displayed by parent ContentFactory state.
    }
  }
  return <form className="space-y-4" onSubmit={handleSubmit}>
    <div><h3 className="text-ink font-semibold">Character voices</h3><p className="text-sm text-muted mt-1">Choose how dialogue is spoken when the next video is rendered.</p></div>
    <label className="block text-sm text-ink" htmlFor={`voice-provider-${channel.id}`}>Voice engine</label>
    <select id={`voice-provider-${channel.id}`} className="input-field w-full" value={provider} onChange={e => { const next = e.target.value; setProvider(next); setVoiceOne(next === 'mithi' ? 'charvi' : next === 'kokoro' ? 'af_heart' : 'en-US-Neural2-F'); setVoiceTwo(next === 'mithi' ? 'anirban' : next === 'kokoro' ? 'am_adam' : 'en-US-Neural2-D'); setVoiceThree(''); setDirty(true); }}>
      <option value="offline">Basic offline voices</option><option value="mithi">Mithi local Hindi voices</option><option value="kokoro">Kokoro offline voices</option><option value="google">Google Cloud Neural2</option>
    </select>
    {provider !== 'offline' && <>
      <div className="grid sm:grid-cols-3 gap-4">
        {[[voiceOne, setVoiceOne, 'First character', false], [voiceTwo, setVoiceTwo, 'Second character', false], [voiceThree, setVoiceThree, 'Third character (optional)', true]].map(([value, setter, label, allowEmpty]) => (
          <label key={label} className="text-sm text-ink space-y-2"><span className="block">{label}</span><select className="input-field w-full" value={value} onChange={e => { setter(e.target.value); setDirty(true); }}><VoiceSelectOptions provider={provider} includeAuto={allowEmpty} /></select></label>
        ))}
      </div>
      <p className="text-sm text-muted">{provider === 'mithi' ? 'Hindi speech runs locally without a speech API key. The model must be installed on the server.' : provider === 'kokoro' ? 'Runs locally on the server using English voices. No speech API key is required.' : 'Requires Google Cloud Text-to-Speech credentials and billing setup. This workspace limits requests to 750,000 characters per UTC month; other Google usage is not included.'}</p>
    </>}
    <div className="flex flex-wrap items-center gap-3"><button className="btn-ghost px-4 py-2" disabled={busy}>Save voices</button>{dirty && <button type="button" className="btn-quiet px-3 py-2 text-sm" disabled={busy} onClick={() => { syncVoices(channel); setDirty(false); }}>Reload saved voices</button>}</div>
  </form>;
}

function ClipSources({ channel }) {
  const [urls, setUrls] = useState('');
  const [score, setScore] = useState(75);
  const [sources, setSources] = useState([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const base = `/api/factory/channels/${channel.id}/clip-sources`;
  const refresh = useCallback(async () => {
    const result = await apiJson(base);
    setSources(result.sources);
  }, [base]);
  useEffect(() => {
    refresh().catch(() => setMessage('Could not load video sources.'));
    const timer = setInterval(() => refresh().catch(() => {}), 10000);
    return () => clearInterval(timer);
  }, [refresh]);
  async function submit(e) {
    e.preventDefault(); setBusy(true); setMessage('');
    try {
      const result = await apiJson(base, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ urls: urls.split(/\s+/).filter(Boolean), min_score: Number(score) }) });
      setUrls(''); setMessage(`${result.added} video(s) added. ${result.duplicates} already in this project.`); await refresh();
    } catch (err) { setMessage(err.message || 'Could not add videos.'); }
    finally { setBusy(false); }
  }
  async function retry(id) {
    setBusy(true); setMessage('');
    try { await apiJson(`${base}/${id}/retry`, { method: 'POST' }); await refresh(); }
    catch (err) { setMessage(err.message || 'Could not retry.'); }
    finally { setBusy(false); }
  }
  return <div className="card p-5 space-y-4"><div><h2 className="text-lg font-semibold text-ink">Turn streams into scheduled clips</h2><p className="text-sm text-muted">Add YouTube video or stream links, one per line. Eligible clips follow this project’s YouTube schedule. Scores are estimates, not guarantees of views.</p></div>
    {(!channel.connections.youtube.connected || channel.settings.publishing_mode !== 'automatic') && <p className="rounded-xl bg-paper2 p-3 text-sm text-muted">Connect a YouTube channel and choose automatic publishing in Settings & accounts to schedule qualifying clips.</p>}
    <form className="space-y-3" onSubmit={submit}><label className="block text-sm">YouTube URLs<textarea className="input-field w-full mt-1" rows={4} required value={urls} onChange={e => setUrls(e.target.value)} placeholder="https://www.youtube.com/watch?v=…" /></label><label className="block text-sm">Minimum score (0–100)<input className="input-field block mt-1" type="number" min="0" max="100" required value={score} onChange={e => setScore(e.target.value)} /></label><button className="btn-primary px-4 py-2" disabled={busy}>Add videos</button></form>
    {message && <p role="status" className="text-sm text-muted">{message}</p>}
    <ul className="space-y-2">{sources.map(source => <li key={source.video_id} className="flex flex-wrap justify-between gap-2 border-t border-rule pt-2 text-sm"><span><a className="text-brass underline" href={`https://www.youtube.com/watch?v=${source.video_id}`} target="_blank" rel="noreferrer">{source.video_id}</a> · {source.status} · minimum {source.min_score}{source.error && ` · ${source.error}`}</span>{source.status === 'failed' && <button type="button" className="text-brass" disabled={busy} onClick={() => retry(source.video_id)}>Retry</button>}</li>)}</ul>
    {channel.ideas?.length > 0 && <div className="space-y-3"><h3 className="text-sm font-semibold">Clips</h3><div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{channel.ideas.map(clip => <article key={clip.id} className="rounded-xl border border-rule bg-paper2 p-3 space-y-2"><h4 className="text-sm font-medium text-ink break-words">{clip.idea}</h4><p className="text-xs text-muted">{clip.youtube_publication_status || clip.schedule_status || 'ready'}{clip.scheduled_at && ` · ${new Date(clip.scheduled_at).toLocaleString()}`}</p>{clip.video_ready === 1 ? <><video controls preload="metadata" playsInline className="w-full max-h-[360px] rounded-lg bg-black" src={`/api/factory/ideas/${clip.id}/video?inline=true`} aria-label={`Preview ${clip.idea}`} /><a className="inline-block text-sm text-brass underline" href={`/api/factory/ideas/${clip.id}/video`} download>Download clip</a></> : <p className="text-xs text-muted">Preview unavailable until the clip is ready.</p>}</article>)}</div></div>}
  </div>;
}

export function ProjectSettings({ channel, busy, save, disconnectAccount, retryProduction }) {
  const [style, setStyle] = useState(channel.settings.style);
  const [visualStyle, setVisualStyle] = useState(channel.settings.visual_style || 'illustrated');
  const [language, setLanguage] = useState(channel.settings.language || 'en');
  const [scenePreset, setScenePreset] = useState(channel.story_profile?.scene_preset || 'auto');
  const [captionsEnabled, setCaptionsEnabled] = useState(channel.story_profile?.captions_enabled ?? true);
  const [musicEnabled, setMusicEnabled] = useState(channel.story_profile?.music_enabled ?? true);
  const [characters, setCharacters] = useState(channel.story_profile?.characters || []);
  const [dailyTarget, setDailyTarget] = useState(channel.settings.daily_target);
  const [publishingMode, setPublishingMode] = useState(channel.settings.publishing_mode);
  const [customSchedule, setCustomSchedule] = useState((channel.settings.schedule_times || []).length > 0);
  const [scheduleTimes, setScheduleTimes] = useState(channel.settings.schedule_times || []);
  const [scheduleTimezone, setScheduleTimezone] = useState(() => {
    const zone = channel.settings.schedule_timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
    return zone === 'Asia/Calcutta' ? 'Asia/Kolkata' : zone;
  });
  const [dirty, setDirty] = useState(false);
  const channelIdRef = useRef(channel.id);

  const syncFromChannel = useCallback(ch => {
    setStyle(ch.settings.style);
    setVisualStyle(ch.settings.visual_style || 'illustrated');
    setLanguage(ch.settings.language || 'en');
    setScenePreset(ch.story_profile?.scene_preset || 'auto');
    setCaptionsEnabled(ch.story_profile?.captions_enabled ?? true);
    setMusicEnabled(ch.story_profile?.music_enabled ?? true);
    setCharacters(ch.story_profile?.characters || []);
    setDailyTarget(ch.settings.daily_target);
    setPublishingMode(ch.settings.publishing_mode);
    setCustomSchedule((ch.settings.schedule_times || []).length > 0);
    setScheduleTimes(ch.settings.schedule_times || []);
    const zone = ch.settings.schedule_timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
    setScheduleTimezone(zone === 'Asia/Calcutta' ? 'Asia/Kolkata' : zone);
  }, []);

  useEffect(() => {
    if (channel.id !== channelIdRef.current) {
      channelIdRef.current = channel.id;
      syncFromChannel(channel);
      setDirty(false);
      return;
    }
    if (!dirty) {
      syncFromChannel(channel);
    }
  }, [channel, dirty, syncFromChannel]);

  const timezones = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : [];
  const timezoneOptions = [...new Set([scheduleTimezone, 'UTC', ...timezones])];
  function changeTarget(value) {
    setDirty(true);
    setDailyTarget(value);
    const count = Number(value);
    if (Number.isInteger(count) && count >= 1 && count <= 20) {
      setScheduleTimes(previous => Array.from({ length: count }, (_, i) => {
        const minutes = Math.floor(i * 1440 / count);
        return previous[i] || `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
      }));
    }
  }
  function addCharacter() {
    if (characters.length >= 4) return;
    const defaults = [
      { name: 'Maya', role: 'practical lead', presentation: 'woman', skin_tone: 'warm', hair_style: 'long_wavy', hair_color: 'black', outfit_style: 'sweater', outfit_color: 'terracotta', accessory: 'none', prop: 'laptop', voice: '' },
      { name: 'Jordan', role: 'counterpart', presentation: 'man', skin_tone: 'fair', hair_style: 'short_part', hair_color: 'espresso', outfit_style: 'polo', outfit_color: 'teal', accessory: 'none', prop: 'coffee_cup', voice: '' },
      { name: 'Priya', role: 'teammate', presentation: 'woman', skin_tone: 'tan', hair_style: 'ponytail', hair_color: 'black', outfit_style: 'blazer', outfit_color: 'sage', accessory: 'glasses', prop: 'clipboard', voice: '' },
      { name: 'Alex', role: 'guest', presentation: 'person', skin_tone: 'medium', hair_style: 'curly', hair_color: 'chestnut', outfit_style: 'hoodie', outfit_color: 'plum', accessory: 'none', prop: 'phone', voice: '' },
    ];
    setCharacters(curr => [...curr, defaults[curr.length % defaults.length]]);
    setDirty(true);
  }
  function updateCharacter(index, field, value) {
    setCharacters(curr => curr.map((item, i) => i === index ? { ...item, [field]: value } : item));
    setDirty(true);
  }
  function removeCharacter(index) {
    setCharacters(curr => curr.filter((_, i) => i !== index));
    setDirty(true);
  }
  const activeProvider = channel.voice_settings?.provider || 'offline';
  return <div className="space-y-6">
    <section className="rounded-2xl border border-rule bg-paper2 p-5 sm:p-6 space-y-4">
      <div><h3 className="text-lg text-ink font-semibold">Connected accounts</h3><p className="text-sm text-muted mt-1">Choose where this project publishes.</p></div>
      <div className="grid sm:grid-cols-2 gap-3"><div className="rounded-xl border border-rule p-4 space-y-2">
      <p className="text-sm text-muted mt-1">YouTube: {channel.connections.youtube.connected ? channel.connections.youtube.channel_title : 'Not connected'}</p>
      {channel.connections.youtube.connected
        ? <button type="button" className="btn-quiet px-3 py-2" disabled={busy} onClick={() => disconnectAccount(channel.id, 'youtube')}>Disconnect YouTube</button>
        : channel.connections.youtube.available ? <a className="text-brass underline" href={`/api/factory/channels/${channel.id}/youtube/connect`}>Connect YouTube</a>
          : <p className="text-sm text-muted">YouTube connection needs server credentials.</p>}
      </div><div className="rounded-xl border border-rule p-4 space-y-2"><p className="text-sm text-muted">Instagram: {channel.connections.instagram.connected ? `@${channel.connections.instagram.username}` : 'Not connected'}</p>
      {channel.connections.instagram.connected
        ? <button type="button" className="btn-quiet px-3 py-2" disabled={busy} onClick={() => disconnectAccount(channel.id, 'instagram')}>Disconnect Instagram</button>
        : channel.connections.instagram.available ? <a className="text-brass underline" href={`/api/factory/channels/${channel.id}/instagram/connect`}>Connect Instagram</a>
          : <p className="text-sm text-muted">Instagram connection needs a Meta app and a professional account.</p>}</div></div>
    </section>
    <form className="space-y-6" onSubmit={async e => { e.preventDefault(); try { const response = await save(channel.id, { style, visual_style: visualStyle, language, daily_target: Number(dailyTarget), publishing_mode: publishingMode, schedule_times: customSchedule ? scheduleTimes : [], schedule_timezone: customSchedule ? scheduleTimezone : null, ...(channel.content_type !== 'gaming_clips' ? { story_profile: { scene_preset: scenePreset, captions_enabled: captionsEnabled, music_enabled: musicEnabled, voice_three: channel.story_profile?.voice_three || '', characters } } : {}) }); if (response?.story_profile) { setScenePreset(response.story_profile.scene_preset || 'auto'); setCaptionsEnabled(response.story_profile.captions_enabled ?? true); setMusicEnabled(response.story_profile.music_enabled ?? true); setCharacters(response.story_profile.characters || []); } setDirty(false); } catch { /* error shown in parent banner */ } }}>
      <section className="rounded-2xl border border-rule bg-paper2 p-5 sm:p-6 space-y-3"><div><h3 className="text-lg text-ink font-semibold">Creative direction</h3><p className="text-sm text-muted mt-1">Guide the stories this project creates.</p></div>
      {['mystery_stories', 'custom_stories'].includes(channel.content_type) && <div className="space-y-2"><label className="block text-sm text-ink" htmlFor={`visual-style-${channel.id}`}>Visual style</label><select id={`visual-style-${channel.id}`} className="input-field w-full" value={visualStyle} onChange={e => { setVisualStyle(e.target.value); setDirty(true); }}><option value="illustrated">Cohesive illustrated animation (local, free)</option><option value="motion_comic">Prompt-directed motion comic (Cloudflare Workers AI)</option></select><p className="text-sm text-muted">Illustrated animation renders locally with consistent characters and shot changes. Motion comic uses Cloudflare Workers AI. Changes apply to future renders.</p></div>}
      {channel.content_type !== 'gaming_clips' && <div className="space-y-2"><label className="block text-sm text-ink" htmlFor={`language-${channel.id}`}>Video language</label><select id={`language-${channel.id}`} className="input-field w-full" value={language} onChange={e => { setLanguage(e.target.value); setDirty(true); }}><option value="en">English</option><option value="hi">Hindi</option></select><p className="text-sm text-muted">Changing the language sets the matching local voice engine and metadata language for future videos.</p></div>}
      {channel.content_type === 'custom_stories' && <VisualPreset id={`artwork-theme-${channel.id}`} direction={style} setDirection={next => { setStyle(next); setDirty(true); }} />}
      <label className="block text-sm text-ink" htmlFor={`style-${channel.id}`}>Creative direction</label>
      <textarea id={`style-${channel.id}`} className="input-field w-full" rows={3} maxLength={2000} value={style} onChange={e => { setStyle(e.target.value); setDirty(true); }} placeholder="e.g. Short, funny stories with a clear hook, relatable tension, and a surprising payoff" />
      <p className="text-sm text-muted">Used when generating ideas and scripts for story projects.</p></section>
      {channel.content_type !== 'gaming_clips' && <section className="rounded-2xl border border-rule bg-paper2 p-5 sm:p-6 space-y-4">
        <div><h3 className="text-lg text-ink font-semibold">Scene, captions & cast</h3><p className="text-sm text-muted mt-1">Customize the room setting, captions, music bed, and recurring characters for this channel.</p></div>
        <div className="grid sm:grid-cols-2 gap-4">
          <label className="text-sm text-ink space-y-2"><span className="block">Scene setting</span><select className="input-field w-full" value={scenePreset} onChange={e => { setScenePreset(e.target.value); setDirty(true); }}>{sceneOptions.map(([val, label]) => <option key={val} value={val}>{label}</option>)}</select></label>
          <div className="space-y-3 pt-1">
            <label className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" checked={captionsEnabled} onChange={e => { setCaptionsEnabled(e.target.checked); setDirty(true); }} /> Show timed captions</label>
            <label className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" checked={musicEnabled} onChange={e => { setMusicEnabled(e.target.checked); setDirty(true); }} /> Include subtle background music bed</label>
          </div>
        </div>
        <div className="border-t border-rule pt-4 space-y-3">
          <div className="flex items-center justify-between gap-2"><div><h4 className="text-sm font-semibold text-ink">Cast & character alignment</h4><p className="text-xs text-muted">Keep character names, appearances, and voices consistent across episodes.</p></div>{characters.length < 4 && <button type="button" className="btn-ghost px-3 py-1.5 text-sm" onClick={addCharacter}>Add character</button>}</div>
          {characters.length === 0 && <p className="text-xs text-muted">Using default cast for this project type and language. Add characters to define a custom cast.</p>}
          <div className="space-y-3">{characters.map((char, idx) => <div key={idx} className="rounded-xl border border-rule p-3 space-y-3">
            <div className="flex items-center justify-between gap-2"><span className="text-xs font-mono text-muted">Character {idx + 1}</span><button type="button" className="text-xs text-danger hover:underline" onClick={() => removeCharacter(idx)}>Remove</button></div>
            <div className="grid sm:grid-cols-3 gap-3">
              <label className="text-xs text-ink space-y-1"><span className="block">Name</span><input className="input-field w-full" maxLength={28} required value={char.name} onChange={e => updateCharacter(idx, 'name', e.target.value)} /></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Role</span><input className="input-field w-full" maxLength={80} value={char.role || ''} onChange={e => updateCharacter(idx, 'role', e.target.value)} placeholder="e.g. designer" /></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Presentation</span><select className="input-field w-full" value={char.presentation || 'auto'} onChange={e => updateCharacter(idx, 'presentation', e.target.value)}>{presentationOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Skin tone</span><select className="input-field w-full" value={char.skin_tone || 'warm'} onChange={e => updateCharacter(idx, 'skin_tone', e.target.value)}>{skinOptions.map(v => <option key={v} value={v}>{v}</option>)}</select></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Hair style</span><select className="input-field w-full" value={char.hair_style || 'short_part'} onChange={e => updateCharacter(idx, 'hair_style', e.target.value)}>{hairStyleOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Hair color</span><select className="input-field w-full" value={char.hair_color || 'black'} onChange={e => updateCharacter(idx, 'hair_color', e.target.value)}>{hairColorOptions.map(v => <option key={v} value={v}>{v}</option>)}</select></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Outfit</span><select className="input-field w-full" value={char.outfit_style || 'polo'} onChange={e => updateCharacter(idx, 'outfit_style', e.target.value)}>{outfitStyleOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Outfit color</span><select className="input-field w-full" value={char.outfit_color || 'teal'} onChange={e => updateCharacter(idx, 'outfit_color', e.target.value)}>{outfitColorOptions.map(v => <option key={v} value={v}>{v}</option>)}</select></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Accessory</span><select className="input-field w-full" value={char.accessory || 'none'} onChange={e => updateCharacter(idx, 'accessory', e.target.value)}>{accessoryOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              <label className="text-xs text-ink space-y-1"><span className="block">Prop</span><select className="input-field w-full" value={char.prop || 'auto'} onChange={e => updateCharacter(idx, 'prop', e.target.value)}>{propOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              {activeProvider !== 'offline' && <label className="text-xs text-ink space-y-1 sm:col-span-2"><span className="block">Assigned voice</span><select className="input-field w-full" value={char.voice || ''} onChange={e => updateCharacter(idx, 'voice', e.target.value)}><VoiceSelectOptions provider={activeProvider} includeAuto /></select></label>}
            </div>
          </div>)}</div>
        </div>
      </section>}
      <section className="rounded-2xl border border-rule bg-paper2 p-5 sm:p-6 space-y-4"><div><h3 className="text-lg text-ink font-semibold">Publishing schedule</h3><p className="text-sm text-muted mt-1">Set your daily target and preferred posting times.</p></div>
      <label className="block text-sm text-ink" htmlFor={`target-${channel.id}`}>Videos per day</label>
      <input id={`target-${channel.id}`} className="input-field w-full" type="number" min="1" max="20" required value={dailyTarget} onChange={e => changeTarget(e.target.value)} />
      <div className="rounded-xl border border-rule bg-paper2 p-4 space-y-4">
        <div><h4 className="text-sm font-semibold text-ink">Publishing times</h4><p className="text-sm text-muted mt-1">Choose when each day's videos should post. The same video is scheduled for both connected platforms.</p></div>
        <label className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" checked={customSchedule} onChange={e => { setCustomSchedule(e.target.checked); setDirty(true); if (e.target.checked) changeTarget(dailyTarget); }} /> Choose specific times</label>
        {customSchedule && <>
          <label className="block text-sm text-ink" htmlFor={`zone-${channel.id}`}>Time zone</label>
          <select id={`zone-${channel.id}`} className="input-field w-full" value={scheduleTimezone} onChange={e => { setScheduleTimezone(e.target.value); setDirty(true); }}>{timezoneOptions.map(zone => <option value={zone} key={zone}>{zone.replaceAll('_', ' ')}</option>)}</select>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">{scheduleTimes.map((value, index) => <label key={index} className="text-sm text-ink space-y-1"><span className="block">Post {index + 1}</span><input type="time" required aria-label={`Post ${index + 1} time`} className="input-field w-full" value={value} onChange={e => { setScheduleTimes(current => current.map((time, i) => i === index ? e.target.value : time)); setDirty(true); }} /></label>)}</div>
          <p className="text-sm text-muted">Saving changes moves pending posts to the next available times. Posts already published or in progress are not changed.</p>
          {new Set(scheduleTimes).size !== scheduleTimes.length && <p role="alert" className="text-sm text-danger">Choose a different time for each post.</p>}
        </>}
      </div>
      <label className="block text-sm text-ink" htmlFor={`mode-${channel.id}`}>Publishing preference</label>
      <select id={`mode-${channel.id}`} className="input-field w-full" value={publishingMode} onChange={e => { setPublishingMode(e.target.value); setDirty(true); }}>
        <option value="manual">Manual publishing</option><option value="automatic">Automatic publishing</option>
      </select>
      <p className="text-sm text-muted">Automatic mode creates and publishes stories without review. Manual mode lets you review ideas, scripts, and videos.{!customSchedule && ' Existing scheduled posts keep their times; new posts are spaced throughout the day.'}</p>
      </section><div className="flex flex-wrap items-center gap-3"><button className="btn-primary px-5 py-2.5" disabled={busy || (customSchedule && (scheduleTimes.length !== Number(dailyTarget) || new Set(scheduleTimes).size !== scheduleTimes.length))}>Save settings</button>{dirty && <button type="button" className="btn-ghost px-4 py-2 text-sm" disabled={busy} onClick={() => { syncFromChannel(channel); setDirty(false); }}>Reload saved settings</button>}</div>
    </form>
    {channel.auto_production.status === 'failed' && <div role="alert" className="text-sm text-danger">
      <p>{channel.auto_production.error || 'Automatic production stopped.'}</p>
      <button type="button" className="btn-ghost px-3 py-2" disabled={busy} onClick={() => retryProduction(channel.id)}>Retry production</button>
    </div>}
    {['generating', 'rendering'].includes(channel.auto_production.status) && <p role="status" className="text-sm text-muted">Automatic production: {channel.auto_production.status}.</p>}
  </div>;
}

function StoryArtwork({ idea }) {
  const [role, setRole] = useState('cutaway');
  const [file, setFile] = useState(null);
  const [message, setMessage] = useState('');
  const [uploading, setUploading] = useState(false);
  const speakers = [...new Set((idea.script || '').split('\n').map(line => line.match(/^\s*([\p{L}\p{N}_][\p{L}\p{N}\p{M}_ .'\u2019-]{0,27}):\s*\S/u)?.[1]).filter(name => name && !['title', 'scene', 'setting', 'narration', 'hook', 'description'].includes(name.toLowerCase())))].slice(0, 3);
  async function upload(event) {
    event.preventDefault(); if (!file) return;
    setUploading(true); setMessage('');
    try {
      const body = new FormData(); body.append('role', role); body.append('file', file);
      await apiJson(`/api/factory/ideas/${idea.id}/artwork`, { method: 'POST', body });
      setMessage('Artwork saved for the next render. Existing videos are unchanged.');
    } catch (error) { setMessage(error.detail || 'Could not save artwork.'); }
    finally { setUploading(false); }
  }
  return <form onSubmit={upload} className="rounded-xl border border-rule bg-paper2 p-4 space-y-3">
    <div><h4 className="text-sm text-ink font-semibold">Story artwork</h4><p className="text-sm text-muted mt-1">Optionally add an image made in Google Flow. Missing images are generated with Cloudflare.</p></div>
    <label className="block text-sm text-ink">Use image for<select className="input-field w-full mt-1" value={role} onChange={e => setRole(e.target.value)}><option value="cutaway">Establishing shot</option>{speakers.map((speaker, index) => <option key={speaker} value={`speaker-${index + 1}`}>{speaker}</option>)}</select></label>
    <label className="block text-sm text-ink">Image file<input type="file" accept="image/png,image/jpeg,image/webp" className="block w-full mt-2 text-sm" onChange={e => setFile(e.target.files?.[0] || null)} /></label>
    <button className="btn-ghost px-3 py-2" disabled={!file || uploading || idea.render_status === 'processing'}>{uploading ? 'Saving…' : 'Save artwork'}</button>
    {message && <p role="status" className="text-sm text-muted">{message}</p>}
  </form>;
}

function ScriptEditor({ idea, busy, act, youtubeConnected, instagramConnected, motionComic }) {
  const [draft, setDraft] = useState(idea.script || '');
  const changed = draft.trim() !== (idea.script || '');
  return <div className="space-y-2 pt-2">
    <p className="text-sm text-ink font-semibold">Script {idea.script_status && `· ${statuses[idea.script_status]}`}</p>
    {idea.script ? <>
      <label htmlFor={`script-${idea.id}`} className="block text-sm text-muted">Edit script</label>
      <textarea id={`script-${idea.id}`} className="input-field w-full" rows={10} maxLength={12000}
        value={draft} onChange={e => setDraft(e.target.value)} />
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn-ghost px-3 py-2" disabled={busy || !changed || !draft.trim()}
          onClick={() => act(idea, 'save', draft)}>Save script</button>
        {idea.script_status !== 'approved' && <button type="button" className="btn-ghost px-3 py-2" disabled={busy || changed || idea.status !== 'approved'}
          onClick={() => act(idea, 'approved')}>Approve script</button>}
        {idea.script_status !== 'rejected' && <button type="button" className="btn-quiet px-3 py-2" disabled={busy || changed || idea.status !== 'approved'}
          onClick={() => act(idea, 'rejected')}>Reject script</button>}
      </div>
      <p className="text-sm text-muted">Saving edits sends the script back for review.</p>
    </> : <p className="text-sm text-muted">Approve the idea, then generate a script using your saved Gemini key.</p>}
    <button type="button" className="btn-quiet px-3 py-2" disabled={busy || idea.status !== 'approved' || changed}
      onClick={() => { if (!idea.script || window.confirm('Replace this script with a new draft?')) act(idea, 'generate'); }}>
      {idea.script ? 'Generate a new draft' : 'Generate script'}
    </button>
    {motionComic && idea.script && !changed && <StoryArtwork key={`${idea.id}-${idea.script_revision}`} idea={idea} />}
    {idea.script_status === 'approved' && idea.status === 'approved' && <div className="space-y-2 pt-2">
      <p className="text-sm text-muted">Render an illustrated draft using this project’s voice settings.</p>
      <button type="button" className="btn-ghost px-3 py-2" disabled={busy || changed || idea.render_status === 'processing'} onClick={() => act(idea, 'render')}>Render skit</button>
      {idea.render_status === 'processing' && <p role="status" className="text-sm text-muted">Rendering in the background. You can leave this page.</p>}
      {idea.render_status === 'failed' && <p role="alert" className="text-sm text-danger">{idea.render_error || 'Rendering failed. Try again.'}</p>}
      {idea.video_ready === 1 && <div className="space-y-2">
        <video controls preload="metadata" playsInline className="w-full max-w-[260px] rounded-lg bg-black" src={`/api/factory/ideas/${idea.id}/video?inline=true`} />
        <p><a className="text-brass underline" href={`/api/factory/ideas/${idea.id}/video`} download>Download skit</a></p>
        <p className="text-sm text-muted">Video review: {statuses[idea.queue_status] || 'Needs review'}</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-ghost px-3 py-2" disabled={busy || idea.queue_status === 'approved'} onClick={() => act(idea, 'video-approved')}>Approve video</button>
          <button type="button" className="btn-quiet px-3 py-2" disabled={busy || idea.queue_status === 'rejected'} onClick={() => act(idea, 'video-rejected')}>Reject video</button>
        </div>
        <p className="text-sm text-muted">{idea.schedule_status === 'pending' ? `${youtubeConnected ? "Scheduled for YouTube" : "Waiting for YouTube account"}: ${new Date(idea.scheduled_at).toLocaleString()}` : idea.schedule_status === 'failed' ? 'Scheduled upload failed. Check YouTube Studio before retrying.' : 'In automatic mode, approving a video schedules it for YouTube.'}</p>
        {idea.instagram_schedule_status === 'pending' && <p className="text-sm text-muted">{instagramConnected ? 'Scheduled for Instagram: ' + new Date(idea.instagram_scheduled_at).toLocaleString() : 'Waiting for Instagram account'}</p>}
        {idea.schedule_status === 'held' || idea.instagram_schedule_status === 'held' ? <p className="text-sm text-muted">This post missed its slot while disconnected. Use the publish button below to catch up.</p> : null}
        {idea.instagram_schedule_status === 'failed' && <p className="text-sm text-muted">Scheduled Instagram upload failed. Check Instagram before retrying.</p>}
        {idea.youtube_publication_status === 'published' && <p><a className="text-brass underline" href={`https://www.youtube.com/watch?v=${encodeURIComponent(idea.youtube_video_id)}`} target="_blank" rel="noreferrer">View published YouTube video</a> · {new Date(idea.youtube_published_at).toLocaleString()}</p>}
        {['preparing', 'uploading', 'uncertain'].includes(idea.youtube_publication_status) && <p role="status" className="text-sm text-muted">Upload is in progress or its outcome is uncertain. Check YouTube Studio before attempting another upload.</p>}
        {idea.youtube_publication_status === 'uncertain' && <button type="button" className="btn-quiet px-3 py-2" disabled={busy} onClick={() => { if (window.confirm('Have you checked YouTube Studio and confirmed this video was not published?')) act(idea, 'confirm-youtube'); }}>I checked YouTube — allow retry</button>}
        {idea.queue_status === 'approved' && youtubeConnected && !['published', 'preparing', 'uploading', 'uncertain'].includes(idea.youtube_publication_status) &&
          <button type="button" className="btn-primary px-3 py-2" disabled={busy} onClick={() => act(idea, 'publish-youtube')}>Publish to YouTube</button>}
        {idea.instagram_publication_status === 'published' && <p className="text-sm text-muted">Published to Instagram · {new Date(idea.instagram_published_at).toLocaleString()}</p>}
        {['preparing', 'uploading', 'uncertain'].includes(idea.instagram_publication_status) && <p role="status" className="text-sm text-muted">Instagram upload is in progress or uncertain. Check Instagram before trying again.</p>}
        {idea.instagram_publication_status === 'uncertain' && <button type="button" className="btn-quiet px-3 py-2" disabled={busy} onClick={() => { if (window.confirm('Have you checked Instagram and confirmed this video was not published?')) act(idea, 'confirm-instagram'); }}>I checked Instagram — allow retry</button>}
        {idea.queue_status === 'approved' && instagramConnected && !['published', 'preparing', 'uploading', 'uncertain'].includes(idea.instagram_publication_status) &&
          <button type="button" className="btn-primary px-3 py-2" disabled={busy} onClick={() => act(idea, 'publish-instagram')}>Publish to Instagram</button>}
      </div>}
    </div>}
  </div>;
}

export default function ContentFactory() {
  const [channels, setChannels] = useState(null);
  const [name, setName] = useState('');
  const [type, setType] = useState('workplace_skits');
  const [creativeDirection, setCreativeDirection] = useState('');
  const [newVisualStyle, setNewVisualStyle] = useState('illustrated');
  const [newLanguage, setNewLanguage] = useState('en');
  const [newScenePreset, setNewScenePreset] = useState('auto');
  const [ideas, setIdeas] = useState({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [selectedId, setSelectedId] = useState(factoryRoute);
  const [view, setView] = useState(factoryView);
  const [showCreate, setShowCreate] = useState(false);
  const [search, setSearch] = useState('');
  const [stageFilter, setStageFilter] = useState('all');

  useEffect(() => {
    const sync = () => { setSelectedId(factoryRoute()); setView(factoryView()); setStageFilter('all'); };
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);

  function openProject(id) {
    setSelectedId(id);
    setView('drafts');
    setStageFilter('all');
    window.location.hash = projectUrl(id);
  }

  function openView(nextView) {
    setView(nextView);
    window.location.hash = projectUrl(selectedId, nextView);
  }

  const requestNumber = useRef(0);
  const refresh = useCallback(async () => {
    const number = ++requestNumber.current;
    const query = selectedId ? 'project=' + encodeURIComponent(selectedId) : 'summary=true';
    const data = await apiJson('/api/factory/channels?' + query);
    if (number === requestNumber.current) setChannels(data.channels);
  }, [selectedId]);
  const active = channels?.some(channel => ['generating', 'rendering'].includes(channel.auto_production.status) ||
    channel.ideas?.some(idea => idea.render_status === 'processing'));
  useEffect(() => {
    const load = () => refresh().catch(() => setError('Could not load channels.'));
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, active ? 5000 : 60000);
    return () => clearInterval(timer);
  }, [refresh, active]);

  async function scriptAction(idea, action, text) {
    setBusy(true); setError('');
    try {
      const base = `/api/factory/ideas/${idea.id}/script`;
      const options = action === 'generate' ? { method: 'POST' }
        : { method: action === 'save' ? 'PUT' : 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(action === 'save' ? { script: text, revision: idea.script_revision }
              : { status: action, revision: idea.script_revision }) };
      const ideaBase = base.replace(/\/script$/, '');
      if (action === 'confirm-youtube' || action === 'confirm-instagram') {
        await apiJson(`${ideaBase}/${action.slice(8)}/confirm-not-published`, { method: 'POST' });
      } else if (action === 'publish-youtube' || action === 'publish-instagram') {
        await apiJson(`${ideaBase}/${action.slice(8)}/publish`, { method: 'POST' });
      } else if (action.startsWith('video-')) {
        await apiJson(`${ideaBase}/video/review`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: action.slice(6), revision: idea.script_revision }) });
      } else {
        await apiJson(action === 'render' ? `${ideaBase}/render` : action === 'generate' || action === 'save' ? base : `${base}/review`, action === 'render' ? { method: 'POST' } : options);
      }
      await refresh();
    } catch (e) { setError(e.detail || 'Could not update the script.'); }
    finally { setBusy(false); }
  }

  async function submitChannel(event) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const created = await apiJson('/api/factory/channels', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, content_type: type, style: creativeDirection, language: type === 'gaming_clips' ? 'en' : newLanguage, visual_style: ['mystery_stories', 'custom_stories'].includes(type) ? newVisualStyle : 'illustrated', ...(type !== 'gaming_clips' ? { story_profile: { scene_preset: newScenePreset, captions_enabled: true, music_enabled: true, voice_three: '', characters: [] } } : {}) }) });
      setName(''); setCreativeDirection(''); setNewVisualStyle('illustrated'); setNewLanguage('en'); setNewScenePreset('auto'); setShowCreate(false); openProject(created.id); await refresh();
    } catch (e) { setError(e.detail || 'Could not create channel.'); }
    finally { setBusy(false); }
  }
  async function submitIdea(event, channelId) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await apiJson(`/api/factory/channels/${channelId}/ideas`, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ idea: ideas[channelId] || '' }) });
      setIdeas(old => ({ ...old, [channelId]: '' })); await refresh();
    } catch (e) { setError(e.detail || 'Could not save idea.'); }
    finally { setBusy(false); }
  }
  async function generateIdeas(channelId) {
    setBusy(true); setError('');
    try {
      await apiJson(`/api/factory/channels/${channelId}/ideas/generate`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ count: 3 }) });
      await refresh();
    } catch (e) { setError(e.detail || 'Could not generate ideas.'); }
    finally { setBusy(false); }
  }
  async function saveSettings(channelId, settings) {
    setBusy(true); setError('');
    try {
      const result = await apiJson(`/api/factory/channels/${channelId}/settings`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(settings) });
      await refresh();
      return result;
    } catch (e) { setError(e.detail || 'Could not save project settings.'); throw e; }
    finally { setBusy(false); }
  }
  async function saveVoice(channelId, settings) {
    setBusy(true); setError('');
    try {
      const result = await apiJson(`/api/factory/channels/${channelId}/voice`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(settings) });
      await refresh();
      return result;
    } catch (e) { setError(e.detail || 'Could not save voices.'); throw e; }
    finally { setBusy(false); }
  }
  async function disconnectAccount(channelId, platform) {
    setBusy(true); setError('');
    try {
      await apiJson(`/api/factory/channels/${channelId}/${platform}/connection`, { method: 'DELETE' });
      await refresh();
    } catch (e) { setError(e.detail || 'Could not disconnect the account.'); }
    finally { setBusy(false); }
  }
  async function retryProduction(channelId) {
    setBusy(true); setError('');
    try {
      await apiJson(`/api/factory/channels/${channelId}/production/retry`, { method: 'POST' });
      await refresh();
    } catch (e) { setError(e.detail || 'Could not retry production.'); }
    finally { setBusy(false); }
  }
  async function review(id, status) {
    setBusy(true); setError('');
    try {
      await apiJson(`/api/factory/ideas/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status }) });
      await refresh();
    } catch (e) { setError(e.detail || 'Could not update idea.'); }
    finally { setBusy(false); }
  }

  const selected = channels?.find(channel => channel.id === selectedId && channel.ideas);
  const filteredChannels = channels?.filter(channel => channel.name.toLowerCase().includes(search.trim().toLowerCase())) || [];
  const connectedCount = channel => Number(channel.connections.youtube.connected) + Number(channel.connections.instagram.connected);
  const readyCount = channel => channel.ideas.filter(idea => idea.video_ready === 1).length;
  const stageCount = (channel, stage) => channel.ideas.filter(idea => storyStage(idea) === stage).length;
  const visibleIdeas = selected?.ideas?.filter(idea => stageFilter === 'all' || storyStage(idea) === stageFilter) || [];

  return <section className="max-w-[1360px] mx-auto px-4 py-7 sm:px-8 lg:px-10 sm:py-10 space-y-7">
    {error && <div role="alert" className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">{error}</div>}
    {channels === null && !error && <p className="text-muted">Loading projects…</p>}
    {channels && !selectedId && <>
      <header className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
        <div><p className="text-xs font-mono uppercase tracking-[0.18em] text-brass">Your workspace / Content factory</p>
          <h1 className="font-display text-4xl sm:text-5xl text-ink mt-3">Your projects</h1>
          <p className="text-muted mt-3 max-w-xl">A home for every channel, from the first idea to the final video.</p></div>
        <button type="button" className="btn-primary px-5 py-3 shrink-0" onClick={() => setShowCreate(true)}><Plus size={17} /> New project</button>
      </header>
      {showCreate && <form onSubmit={submitChannel} className="card p-5 sm:p-6 space-y-4">
        <div><h2 className="font-display text-xl text-ink">Create a project</h2><p className="text-sm text-muted mt-1">Organize stories, voices and publishing for one channel.</p></div>
        <div className="grid sm:grid-cols-2 gap-4"><label className="text-sm text-ink space-y-2"><span className="block">Project name</span><input className="input-field w-full" value={name} onChange={e => setName(e.target.value)} maxLength={100} placeholder="e.g. Workplace stories" required /></label>
          <label className="text-sm text-ink space-y-2"><span className="block">Content type</span><select className="input-field w-full" value={type} onChange={e => { setType(e.target.value); if (e.target.value === 'workplace_skits') setNewVisualStyle('illustrated'); }}>{Object.entries(types).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label></div>
        {type !== 'gaming_clips' && <div className="grid sm:grid-cols-2 gap-4"><label className="block text-sm text-ink space-y-2"><span className="block">Video language</span><select className="input-field w-full" value={newLanguage} onChange={e => setNewLanguage(e.target.value)}><option value="en">English</option><option value="hi">Hindi</option></select></label><label className="block text-sm text-ink space-y-2"><span className="block">Scene setting</span><select className="input-field w-full" value={newScenePreset} onChange={e => setNewScenePreset(e.target.value)}>{sceneOptions.map(([val, label]) => <option key={val} value={val}>{label}</option>)}</select></label></div>}
        {['mystery_stories', 'custom_stories'].includes(type) && <div className="space-y-2"><label htmlFor="project-visual-style" className="block text-sm text-ink">Visual style</label><select id="project-visual-style" className="input-field w-full" value={newVisualStyle} onChange={e => setNewVisualStyle(e.target.value)}><option value="illustrated">Cohesive illustrated animation (local, free)</option><option value="motion_comic">Prompt-directed motion comic (Cloudflare Workers AI)</option></select><p className="text-sm text-muted">Illustrated animation runs locally without extra API keys. Motion comic uses a Cloudflare Workers AI account.</p></div>}
        {type === 'custom_stories' && <VisualPreset id="new-artwork-theme" direction={creativeDirection} setDirection={setCreativeDirection} />}
        <div className="space-y-2"><label htmlFor="project-creative-direction" className="block text-sm text-ink">What kind of videos do you want to create? <span className="text-muted">(optional)</span></label>
          <textarea id="project-creative-direction" className="input-field w-full" rows={4} maxLength={2000} value={creativeDirection} onChange={e => setCreativeDirection(e.target.value)} placeholder={type === 'workplace_skits' ? 'e.g. Funny office conversations about difficult managers, with dry humor and a surprise ending.' : type === 'mystery_stories' ? 'e.g. Fictional mysteries with a curious opening, hidden clues and a surprising reveal.' : type === 'custom_stories' ? 'e.g. Hindi family dramas with warm watercolor illustrations, natural dialogue and emotional endings.' : 'e.g. Fast-paced gaming highlights with funny reactions and memorable missions.'}/>
          <p className="text-sm text-muted">{type !== 'gaming_clips' ? 'Used when generating ideas and scripts. You can change this later in project settings.' : 'Saved with your project for reference. Gaming clip selection does not yet use this description.'}</p></div>
        <div className="flex gap-2"><button className="btn-primary px-4 py-2" disabled={busy}>Create project</button><button type="button" className="btn-quiet px-4 py-2" onClick={() => setShowCreate(false)}>Cancel</button></div>
      </form>}
      {channels.length > 0 && <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-rule pb-4">
        <div><h2 className="text-ink font-semibold">Projects <span className="ml-2 text-muted font-normal">{channels.length}</span></h2><p className="text-sm text-muted mt-1">Choose a project to manage its production.</p></div>
        <label className="relative w-full sm:w-64"><Search aria-hidden="true" size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted"/><span className="sr-only">Search projects</span><input className="input-field w-full !pl-10" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search projects" /></label>
      </div>}
      {channels.length === 0 && <div className="card p-10 sm:p-14 text-center"><div className="mx-auto w-14 h-14 rounded-2xl bg-brass/10 grid place-items-center text-brass"><FolderOpen size={25}/></div><h2 className="font-display text-2xl text-ink mt-5">Your first project starts here</h2><p className="text-muted mt-2 max-w-md mx-auto">Keep your ideas, videos and publishing settings together in one place.</p><button type="button" className="btn-primary px-4 py-2 mt-6" onClick={() => setShowCreate(true)}>Create a project</button></div>}
      {channels.length > 0 && filteredChannels.length === 0 && <p className="text-muted py-8">No projects match “{search}”.</p>}
      <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">{filteredChannels.map(channel => <button type="button" key={channel.id} onClick={() => openProject(channel.id)} className="group card text-left p-5 sm:p-6 min-w-0 transition duration-200 hover:-translate-y-0.5 hover:border-brass/60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brass">
        <span className="flex items-start justify-between gap-4"><span className={`w-11 h-11 rounded-xl grid place-items-center ${channel.content_type === 'gaming_clips' ? 'bg-coral/10 text-coral' : 'bg-brass/10 text-brass'}`}><Clapperboard size={20}/></span><span className={`rounded-full px-2.5 py-1 text-xs ${channel.auto_production.status === 'failed' ? 'bg-danger/10 text-danger' : 'bg-paper3 text-muted'}`}>{channel.auto_production.status === 'failed' ? 'Needs attention' : ['generating', 'rendering'].includes(channel.auto_production.status) ? 'In progress' : 'Idle'}</span></span>
        <span className="block mt-6 text-lg font-semibold text-ink truncate">{channel.name}</span><span className="block text-sm text-muted mt-1">{types[channel.content_type]}</span>
        <span className="grid grid-cols-3 gap-2 border-t border-rule mt-6 pt-4"><span><span className="block text-ink font-semibold">{channel.stories ?? channel.ideas?.length}</span><span className="block text-xs text-muted mt-1">Stories</span></span><span><span className="block text-ink font-semibold">{channel.ready ?? readyCount(channel)}</span><span className="block text-xs text-muted mt-1">Videos</span></span><span><span className="block text-ink font-semibold">{connectedCount(channel)}/2</span><span className="block text-xs text-muted mt-1">Accounts</span></span></span>
        <span className="flex items-center justify-between gap-3 mt-5 text-xs text-muted"><span>{channel.settings.publishing_mode === 'automatic' ? 'Automatic publishing' : 'Manual review'}</span><span className="flex items-center gap-1 text-brass">Open project <ArrowRight size={15} className="transition-transform group-hover:translate-x-1"/></span></span>
      </button>)}</div>
    </>}
    {channels?.length === 0 && selectedId && !selected && <div className="card p-8"><h1 className="text-xl font-semibold text-ink">Project not found</h1><p className="text-muted mt-2">It may have been removed or the link may be incorrect.</p><button type="button" className="btn-ghost mt-5" onClick={() => openProject(null)}>Back to projects</button></div>}
    {selected && <>
      <header className="space-y-5">
        <button type="button" onClick={() => openProject(null)} className="inline-flex items-center gap-2 text-sm text-muted hover:text-ink"><ArrowLeft size={16}/> All projects</button>
        <div className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-5"><div className="min-w-0"><p className="text-xs font-mono uppercase tracking-[0.16em] text-brass">{types[selected.content_type]}</p><h1 className="font-display text-4xl sm:text-5xl text-ink mt-2 break-words">{selected.name}</h1><p className="text-muted mt-3">{selected.settings.publishing_mode === 'automatic' ? 'Automatic publishing' : 'Manual review'} <span aria-hidden="true">·</span> {selected.settings.daily_target} {selected.settings.daily_target === 1 ? 'video' : 'videos'} per day</p></div>
          <div className="flex flex-wrap items-center gap-2 text-xs"><span className={`rounded-full px-3 py-2 ${selected.auto_production.status === 'failed' ? 'bg-danger/10 text-danger' : 'bg-ok/10 text-ok'}`}>{selected.auto_production.status === 'failed' ? 'Needs attention' : ['generating', 'rendering'].includes(selected.auto_production.status) ? 'Production in progress' : 'Project idle'}</span><span className="rounded-full bg-paper2 border border-rule px-3 py-2 text-muted">{connectedCount(selected)} of 2 accounts connected</span></div>
        </div>
      </header>
      <nav aria-label="Project sections" className="flex gap-1 border-b border-rule overflow-x-auto">{[['drafts', <LayoutGrid size={16}/>, 'Production'], ['performance', <ListVideo size={16}/>, 'Performance'], ['settings', <Settings2 size={16}/>, 'Settings & accounts'], ['voices', <Clapperboard size={16}/>, 'Voices']].map(([id, icon, label]) => <button type="button" key={id} onClick={() => openView(id)} aria-current={view === id ? 'page' : undefined} className={`inline-flex items-center gap-1.5 sm:gap-2 px-2 sm:px-4 py-3.5 text-[13px] sm:text-sm whitespace-nowrap border-b-2 transition-colors ${view === id ? 'border-brass text-ink' : 'border-transparent text-muted hover:text-ink'}`}>{icon}{label}</button>)}</nav>
      {view === 'performance' && <Performance key={selected.id} channel={selected} />}
      {view === 'settings' && <div className="max-w-4xl"><ProjectSettings key={selected.id} channel={selected} busy={busy} save={saveSettings} disconnectAccount={disconnectAccount} retryProduction={retryProduction} /></div>}
      {view === 'voices' && <div className="max-w-3xl card p-6 sm:p-8"><VoiceSettings key={selected.id} channel={selected} busy={busy} save={saveVoice} /></div>}
      {view === 'drafts' && <div className="space-y-7">
        {selected.content_type === 'gaming_clips' && <ClipSources key={selected.id} channel={selected} />}
        {selected.content_type !== 'gaming_clips' && <>
        {selected.uncovered_at && <p className="text-sm text-muted">Next slot needing a video · {new Date(selected.uncovered_at).toLocaleString([], {timeZone: selected.settings.schedule_timezone})} ({selected.settings.schedule_timezone})</p>}
        {selected.auto_production.status === 'failed' && <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger/30 bg-danger/10 p-4 text-sm text-danger"><span>{selected.auto_production.retry_at ? 'Production will retry automatically after ' + new Date(selected.auto_production.retry_at).toLocaleTimeString() : selected.auto_production.error || 'Automatic production stopped.'}</span><button type="button" className="btn-ghost px-3 py-2" disabled={busy} onClick={() => retryProduction(selected.id)}>Retry production</button></div>}
        <div><div className="flex flex-wrap items-end justify-between gap-3 mb-4"><div><p className="text-xs font-mono uppercase tracking-[0.16em] text-muted">Production pipeline</p><h2 className="font-display text-2xl text-ink mt-2">From idea to published</h2></div><p className="text-sm text-muted">Select a stage to filter stories</p></div>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">{stages.map((stage, index) => <button type="button" key={stage.id} aria-pressed={stageFilter === stage.id} onClick={() => setStageFilter(stageFilter === stage.id ? 'all' : stage.id)} className={`text-left rounded-xl border p-4 transition-colors ${stageFilter === stage.id ? 'border-brass bg-brass/10' : 'border-rule bg-paper2 hover:border-rule2'}`}><span className="flex justify-between items-center gap-2"><span className="text-xs font-mono text-muted">0{index + 1}</span>{stage.id === 'published' ? <CheckCircle2 size={16} className="text-muted"/> : <ArrowRight size={15} className="text-muted"/>}</span><span className="block text-2xl font-display text-ink mt-3">{stageCount(selected, stage.id)}</span><span className="block text-sm text-muted mt-1">{stage.label}</span></button>)}</div>
        </div>
        <div className="grid xl:grid-cols-[minmax(0,1fr)_300px] gap-6 items-start">
          <div className="space-y-4 min-w-0"><div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-display text-2xl text-ink">{stageFilter === 'all' ? 'All stories' : stages.find(stage => stage.id === stageFilter)?.label}</h2><p className="text-sm text-muted mt-1">{visibleIdeas.length} {visibleIdeas.length === 1 ? 'story' : 'stories'}{stageFilter !== 'all' && <> · <button type="button" onClick={() => setStageFilter('all')} className="text-brass hover:underline">Show all</button></>}</p></div>{selected.content_type !== 'gaming_clips' && <button type="button" className="btn-ghost px-4 py-2" disabled={busy} onClick={() => generateIdeas(selected.id)}><Sparkles size={16}/> Generate 3 ideas</button>}</div>
            {visibleIdeas.length === 0 && <div className="card p-9 text-center"><ListVideo className="mx-auto text-muted" size={24}/><p className="text-ink font-medium mt-3">{selected.ideas.length ? 'No stories in this stage' : 'No stories yet'}</p><p className="text-sm text-muted mt-1">{selected.ideas.length ? 'Choose another stage to see more.' : 'Add an idea or generate a few to get started.'}</p></div>}
            <div className="space-y-3">{visibleIdeas.map((idea, index) => <details key={idea.id} className="card group overflow-hidden"><summary className="cursor-pointer list-none p-5 flex gap-4 items-start"><span className="relative w-12 h-16 shrink-0 rounded-lg bg-paper3 text-brass grid place-items-center overflow-hidden"><Film size={18}/>{idea.video_ready === 1 && <video aria-hidden="true" muted preload="metadata" className="absolute inset-0 w-full h-full object-cover" src={`/api/factory/ideas/${idea.id}/video?inline=true`} onError={e => { e.currentTarget.style.display = 'none'; }}/>}</span><span className="flex-1 min-w-0"><span className="block text-ink font-medium leading-relaxed break-words">{idea.idea}</span><span className="inline-flex flex-wrap items-center gap-2 text-xs text-muted mt-2"><span>{storyLabel(idea)}</span><span aria-hidden="true">·</span><span>{stages.find(stage => stage.id === storyStage(idea))?.label}</span>{idea.youtube_publication_status === 'published' && <Youtube size={14}/>}</span></span><span aria-hidden="true" className="text-muted text-xl group-open:rotate-45 transition-transform">+</span><span className="sr-only">Open story {index + 1}</span></summary>
              <div className="border-t border-rule p-5 space-y-3"><div className="flex flex-wrap gap-2">{idea.status !== 'approved' && <button type="button" className="btn-ghost px-3 py-2" disabled={busy} onClick={() => review(idea.id, 'approved')}>Approve idea</button>}{idea.status !== 'rejected' && <button type="button" className="btn-quiet px-3 py-2" disabled={busy} onClick={() => review(idea.id, 'rejected')}>Reject</button>}{idea.status !== 'needs_review' && <button type="button" className="btn-quiet px-3 py-2" disabled={busy} onClick={() => review(idea.id, 'needs_review')}>Move to review</button>}</div>
                {selected.content_type !== 'gaming_clips' && <ScriptEditor motionComic={['mystery_stories', 'custom_stories'].includes(selected.content_type) && selected.settings.visual_style === 'motion_comic'} key={`${idea.id}-${idea.script_revision || 0}`} idea={idea} busy={busy} act={scriptAction} youtubeConnected={selected.connections.youtube.connected} instagramConnected={selected.connections.instagram.connected} />}</div></details>)}</div>
          </div>
          <aside className="space-y-4"><form onSubmit={e => submitIdea(e, selected.id)} className="card p-5 space-y-3"><div className="flex items-center gap-2 text-brass"><Plus size={17}/><h2 className="text-sm font-semibold text-ink">Add a story idea</h2></div><label htmlFor={`idea-${selected.id}`} className="sr-only">Describe your idea</label><textarea id={`idea-${selected.id}`} className="input-field w-full" rows={4} maxLength={2000} required value={ideas[selected.id] || ''} onChange={e => setIdeas(old => ({ ...old, [selected.id]: e.target.value }))} placeholder="Describe a moment, topic or story…"/><button className="btn-ghost w-full px-4 py-2" disabled={busy}>Add idea <ArrowRight size={15}/></button></form>
            <div className="rounded-xl border border-rule bg-paper2 p-5"><p className="text-xs font-mono uppercase tracking-[0.14em] text-muted">Project at a glance</p><dl className="mt-4 space-y-3 text-sm"><div className="flex justify-between gap-3"><dt className="text-muted">Publishing</dt><dd className="text-ink text-right">{selected.settings.publishing_mode === 'automatic' ? 'Automatic' : 'Manual'}</dd></div><div className="flex justify-between gap-3"><dt className="text-muted">Daily target</dt><dd className="text-ink">{selected.settings.daily_target} / day</dd></div><div className="flex justify-between gap-3"><dt className="text-muted">Accounts</dt><dd className="text-ink">{connectedCount(selected)} connected</dd></div></dl><button type="button" className="text-brass text-sm mt-5 hover:underline" onClick={() => openView('settings')}>Manage project settings →</button></div>
          </aside>
        </div>
        </>}
      </div>}
    </>}
  </section>;
}
