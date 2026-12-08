import assert from 'node:assert/strict';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import esbuild from '../node_modules/esbuild/lib/main.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');

async function loadCompiledContentFactory(tmpdir) {
  const outfile = path.join(tmpdir, 'ContentFactory.mjs');
  await esbuild.build({
    entryPoints: [path.join(root, 'src/components/ContentFactory.jsx')],
    outfile,
    bundle: true,
    format: 'esm',
    platform: 'neutral',
    jsx: 'automatic',
    plugins: [
      {
        name: 'mock-react-and-icons',
        setup(build) {
          build.onResolve({ filter: /^(react|react\/jsx-runtime|lucide-react)$/ }, args => ({
            path: args.path,
            namespace: 'mock-ext',
          }));
          build.onResolve({ filter: /^\.\.\/lib\/api$/ }, () => ({
            path: 'api',
            namespace: 'mock-ext',
          }));
          build.onLoad({ filter: /.*/, namespace: 'mock-ext' }, args => {
            if (args.path === 'react/jsx-runtime') {
              return {
                contents: `
                  const el = (type, props, key) => ({ type, props: props || {}, key });
                  export const jsx = el;
                  export const jsxs = el;
                  export const Fragment = Symbol('Fragment');
                `,
                loader: 'js',
              };
            }
            if (args.path === 'react') {
              return {
                contents: `
                  const H = () => globalThis.__MOCK_HOOKS__;
                  export const useState = init => H().useState(init);
                  export const useEffect = (fn, deps) => H().useEffect(fn, deps);
                  export const useRef = init => H().useRef(init);
                  export const useCallback = (fn, deps) => H().useCallback(fn, deps);
                `,
                loader: 'js',
              };
            }
            if (args.path === 'lucide-react') {
              return {
                contents: `
                  const Icon = () => null;
                  export const ArrowLeft = Icon, ArrowRight = Icon, CheckCircle2 = Icon,
                    Clapperboard = Icon, Film = Icon, FolderOpen = Icon, LayoutGrid = Icon,
                    ListVideo = Icon, Plus = Icon, Search = Icon, Settings2 = Icon,
                    Sparkles = Icon, Youtube = Icon;
                `,
                loader: 'js',
              };
            }
            return {
              contents: `export const apiJson = async () => ({ channels: [] });`,
              loader: 'js',
            };
          });
        },
      },
    ],
  });
  return import(pathToFileURL(outfile).href);
}

function createHarness(Component) {
  const states = [];
  const refs = [];
  const effects = [];
  const callbacks = [];
  let cursor = { s: 0, r: 0, e: 0, c: 0 };

  const hooks = {
    useState(init) {
      const i = cursor.s++;
      if (!(i in states)) states[i] = typeof init === 'function' ? init() : init;
      const set = val => {
        states[i] = typeof val === 'function' ? val(states[i]) : val;
      };
      return [states[i], set];
    },
    useRef(init) {
      const i = cursor.r++;
      if (!(i in refs)) refs[i] = { current: init };
      return refs[i];
    },
    useCallback(fn, deps) {
      const i = cursor.c++;
      const prev = callbacks[i];
      if (!prev || deps.some((d, k) => !Object.is(d, prev.deps[k]))) {
        callbacks[i] = { fn, deps };
      }
      return callbacks[i].fn;
    },
    useEffect(fn, deps) {
      const i = cursor.e++;
      const prev = effects[i];
      const changed = !prev || !deps || deps.some((d, k) => !Object.is(d, prev.deps[k]));
      effects[i] = { fn, deps, dirty: changed };
    },
  };

  function render(props) {
    globalThis.__MOCK_HOOKS__ = hooks;
    cursor = { s: 0, r: 0, e: 0, c: 0 };
    const tree = Component(props);
    for (const eff of effects) {
      if (eff.dirty) {
        eff.dirty = false;
        eff.fn();
      }
    }
    // Re-render once if effects updated state synchronously, just like React commit flush.
    globalThis.__MOCK_HOOKS__ = hooks;
    cursor = { s: 0, r: 0, e: 0, c: 0 };
    return Component(props);
  }

  return { render };
}

function findNode(node, predicate) {
  if (!node || typeof node !== 'object') return null;
  if (Array.isArray(node)) {
    for (const child of node) {
      const hit = findNode(child, predicate);
      if (hit) return hit;
    }
    return null;
  }
  if (predicate(node)) return node;
  if (node.props?.children) return findNode(node.props.children, predicate);
  return null;
}

function makeChannel(overrides = {}) {
  return {
    id: 'proj-1',
    name: 'Test Project',
    content_type: 'custom_stories',
    connections: {
      youtube: { connected: false, available: false },
      instagram: { connected: false, available: false },
    },
    auto_production: { status: 'idle', error: '' },
    voice_settings: { provider: 'kokoro', voice_one: 'af_heart', voice_two: 'am_adam' },
    settings: {
      style: 'Initial direction',
      visual_style: 'illustrated',
      language: 'en',
      daily_target: 1,
      publishing_mode: 'manual',
      schedule_times: [],
      schedule_timezone: 'UTC',
      ...(overrides.settings || {}),
    },
    story_profile: {
      scene_preset: 'auto',
      captions_enabled: true,
      music_enabled: true,
      voice_three: '',
      characters: [{ name: 'Maya', role: 'lead', presentation: 'woman' }],
      ...(overrides.story_profile || {}),
    },
    ...overrides,
  };
}

test('ProjectSettings preserves unsaved edits across polling refreshes until saved, reloaded, or project changes', async t => {
  const fs = await import('node:fs');
  const os = await import('node:os');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'cf-test-'));
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }));

  const { ProjectSettings, VoiceSettings } = await loadCompiledContentFactory(tmp);

  let savedPayloads = [];
  const save = async (_id, body) => {
    savedPayloads.push(body);
    return { ok: true, story_profile: body.story_profile };
  };

  const h = createHarness(ProjectSettings);
  const ch1 = makeChannel();
  let tree = h.render({ channel: ch1, busy: false, save, disconnectAccount: () => {}, retryProduction: () => {} });

  // Edit creative direction, language, and add a character without saving.
  const styleBox = findNode(tree, n => n.type === 'textarea' && n.props.id === 'style-proj-1');
  styleBox.props.onChange({ target: { value: 'Unsaved custom direction' } });
  const langSelect = findNode(tree, n => n.type === 'select' && n.props.id === 'language-proj-1');
  langSelect.props.onChange({ target: { value: 'hi' } });
  const addBtn = findNode(tree, n => n.type === 'button' && n.props.children === 'Add character');
  addBtn.props.onClick();

  // Simulate background polling replacing channel & story_profile object references (server still has old data).
  const polledChannel = makeChannel({
    settings: { style: 'Initial direction', language: 'en' },
    story_profile: {
      scene_preset: 'break_room',
      captions_enabled: false,
      music_enabled: true,
      voice_three: '',
      characters: [{ name: 'ServerChar', role: 'other', presentation: 'man' }],
    },
  });
  tree = h.render({ channel: polledChannel, busy: false, save, disconnectAccount: () => {}, retryProduction: () => {} });

  assert.equal(findNode(tree, n => n.type === 'textarea' && n.props.id === 'style-proj-1').props.value, 'Unsaved custom direction');
  assert.equal(findNode(tree, n => n.type === 'select' && n.props.id === 'language-proj-1').props.value, 'hi');
  const reloadBtn = findNode(tree, n => n.type === 'button' && n.props.children === 'Reload saved settings');
  assert.ok(reloadBtn, 'Reload saved settings button should appear when dirty');

  // Submitting saves our draft and clears dirty state so subsequent polls apply again.
  const form = findNode(tree, n => n.type === 'form');
  await form.props.onSubmit({ preventDefault: () => {} });
  assert.equal(savedPayloads.length, 1);
  assert.equal(savedPayloads[0].style, 'Unsaved custom direction');
  assert.equal(savedPayloads[0].story_profile.characters.length, 2);

  tree = h.render({
    channel: makeChannel({ settings: { style: 'Server updated after save', language: 'hi' } }),
    busy: false,
    save,
    disconnectAccount: () => {},
    retryProduction: () => {},
  });
  assert.equal(findNode(tree, n => n.type === 'textarea' && n.props.id === 'style-proj-1').props.value, 'Server updated after save');

  // Switching to a different project resets unsaved draft even if dirty.
  findNode(tree, n => n.type === 'textarea' && n.props.id === 'style-proj-1').props.onChange({ target: { value: 'Temp edit' } });
  tree = h.render({ channel: makeChannel({ id: 'proj-2', settings: { style: 'Second project style' } }), busy: false, save, disconnectAccount: () => {}, retryProduction: () => {} });
  assert.equal(findNode(tree, n => n.type === 'textarea' && n.props.id === 'style-proj-2').props.value, 'Second project style');

  // VoiceSettings also preserves unsaved engine edits across background polls.
  const vh = createHarness(VoiceSettings);
  let vTree = vh.render({ channel: ch1, busy: false, save: async () => ({}) });
  findNode(vTree, n => n.type === 'select' && n.props.id === 'voice-provider-proj-1').props.onChange({ target: { value: 'mithi' } });
  vTree = vh.render({ channel: makeChannel({ voice_settings: { provider: 'kokoro', voice_one: 'af_sky', voice_two: 'am_adam' } }), busy: false, save: async () => ({}) });
  assert.equal(findNode(vTree, n => n.type === 'select' && n.props.id === 'voice-provider-proj-1').props.value, 'mithi');
});
