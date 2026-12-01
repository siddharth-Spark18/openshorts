# Content factory setup

Each factory project has its own account connections, creative direction, daily target and publishing mode. Manual mode requires review. Automatic mode creates original workplace skits and publishes approved output without a further review, spaced across the connected accounts. The CPU renderer uses a two-character illustrated office scene with speaker highlighting, simple mouth, hand and blink animation, and captions over the scene. It is not a photorealistic or full character-animation system. Re-render existing skits to use the updated graphics.

## Google Cloud voices

Enable the Cloud Text-to-Speech API and billing in a Google Cloud project, then provide application default credentials to the backend or set `GOOGLE_TTS_CREDENTIALS_JSON` to a service-account JSON credential. Keep the credential private and out of version control. Choose Google Cloud Neural2 and the character voices in the project's Voices tab. This workspace reserves characters before each request and stops at 750,000 characters per UTC month across all projects. Failed requests count conservatively. Usage from other applications or projects using the same Google Cloud billing account is not included in this counter; configure the appropriate Google Cloud quotas too. Changing voices affects the next render, so existing videos must be rendered again.

## YouTube

The private deployment can reuse `DRIVE_CLIENT_ID` and `DRIVE_CLIENT_SECRET`. Alternatively set `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`. Enable the YouTube Data API for that Google Cloud project and add the exact authorized redirect URI configured in `YOUTUBE_OAUTH_REDIRECT_URI` (default `https://openshorts-dev.duckdns.org/api/factory/youtube/callback`). In the factory project, connect the intended YouTube channel and grant the requested upload and channel-read permissions. Connecting Drive does not authorize YouTube.

## Instagram

An Instagram professional account and a Meta app with Instagram Login are required. Set `INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET`, and `INSTAGRAM_OAUTH_REDIRECT_URI` (default `https://openshorts-dev.duckdns.org/api/factory/instagram/callback`). Configure the same redirect in Meta's app dashboard and add the Instagram account to the app. `FACTORY_PUBLIC_SITE_URL` must be the externally reachable HTTPS origin of this deployment. Meta fetches the selected video through a random, temporary link, which expires and is revoked after processing.

## Operations

An upload whose outcome is uncertain is not automatically repeated; check the destination account to avoid duplicates. Once you have verified that a video was not published, the story's retry control can clear the uncertain state. Automatic production stops after an error and can be retried from the project. Each re-render creates a new video version and a separate library item; previous exports remain available. The queue is persisted, and only one skit renders at a time; rendering requires at least 2 GB of free disk. The project target is a pacing goal, not a guarantee of successful posts. Gemini, Google, and Meta availability, credentials, account eligibility, and quotas still apply.

Automatic production generates three ideas and chooses the least similar to the project's recent ideas. It checks dialogue length and speaker count, retries malformed scripts, and stops with an error if no valid script is produced. Rendered speech is checked for silence, and finished files are checked for portrait video and an audio stream before they enter the queue. These mechanical checks do not judge humor, caption accuracy, loudness, or audience response. Existing queued videos are not re-rendered or rechecked by this change.

The project Performance tab fetches basic metrics for up to 50 publications recorded by this workspace. YouTube provides available view, like, and comment counts; Instagram provides available like and comment counts. Missing or inaccessible counts appear as a dash. To enable YouTube watch time, average viewed percentage and individual retention charts, enable YouTube Analytics API in the OAuth client's Google Cloud project, then use **Connect analytics** in the Performance tab and authorize the same channel. An existing upload connection continues to work without the extra analytics permission. Analytics may be delayed or unavailable for individual videos, and only the first 20 YouTube publications receive aggregate watch metrics. Posts not recorded in the workspace are not included. Instagram data depends on the connected account's permissions. Refreshing fetches the current metrics from the platforms and consumes API requests.

Automatic production refreshes performance at most once every 12 hours when it needs a new idea. When at least three YouTube videos have 50 views each, it uses the three ideas with the highest observed (likes + comments) / views as inspiration, alongside the project's own direction; otherwise it proceeds without performance feedback. This small-sample heuristic does not predict virality, and missing analytics do not stop production. Only observations from the last 30 days are used for idea selection.

The renderer holds captions during detected pauses, inserts a short beat between speakers, varies expressions by emotion, and rejects speech containing a very long silent gap. Caption timing uses audio activity and approximate text weighting, not word-level forced alignment; review important videos for timing, pronunciation, and creative quality.

## Kokoro offline voices

Choose **Kokoro offline voices** in a project's Voices tab and select the two English character voices. The quantized model runs on the server CPU without an API key. Each render starts a separate, two-thread speech process and releases its memory after synthesis. Existing renders do not change; render a new version to hear the selected voices. Kokoro does not provide Hindi voices in this configuration. The first Docker build downloads the pinned model files, adding about 115 MB; generation speed depends on server load. If voice generation fails, the project reports an error instead of silently switching voices.

For a non-Docker installation, install `requirements-kokoro.lock` alongside the main requirements and set `KOKORO_MODEL_DIR` to a directory containing the upstream `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` model files. See the [Kokoro ONNX release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0).
