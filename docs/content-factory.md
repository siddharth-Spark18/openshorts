# Content factory

The content factory organizes each channel as a project with its own creative direction, language, schedule, publishing mode, account connections, and queue. The private workspace supports workplace skits, mystery stories, custom stories, and gaming clips. Create a project from the dashboard, configure it, connect the destination accounts, and generate or submit content.

The host and its background workers must be running for generation and scheduled publishing. Credentials, platform permissions, quotas, and availability still apply. No setting guarantees successful delivery or audience reach.

## Story projects

Choose workplace skits, mystery stories, or custom stories. A custom project's prompt supplies its genre, setting, tone, and visual direction. Project language can be English or Hindi; the language also informs script and publishing metadata generation. AI output can still contain mistakes and should be checked when accuracy matters.

Choose a visual style in project settings:

- **Illustrated:** local procedural characters and scenes. It supports workplace, mystery, and custom stories and does not need Cloudflare Workers AI. Scenes include office, break room, hallway, living room, outdoor, mystery, and studio, plus automatic selection.
- **Motion comic:** AI-generated artwork with movement; available for mystery and custom stories. Configure Workers AI credentials described below. It is not full character animation.

Project story settings can define character names, roles, appearance, and voice assignments, alongside the scene, captions, and procedural music options. The illustrated renderer uses wide, speaker-focused, and reaction shots with speaker highlighting. It is a stylized renderer, not photorealistic animation. Caption timing is approximate rather than word-level alignment.

Changing settings affects later generations or renders. Existing exports are not replaced automatically; render again when a change should appear in a queued video. A new render creates a new version and library item, so check the queue and schedule after replacing a video.

## Voices

Choose voices in the project's voice settings. Providers have different language and installation requirements:

- **Kokoro:** local English voices. The Docker image includes the model and runtime; no speech API key is required. Non-Docker installations need `requirements-kokoro.lock` and the model files; see the [Kokoro model release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0).
- **Mithi:** local Hindi voices. Set `ENABLE_MITHI=1` in `.env` before building the private Docker stack, then select the provider in the project. Its additional dependencies and models increase build size and resource needs.
- **Google Cloud Text-to-Speech:** configure Google credentials and choose the appropriate language and available voice. Google Cloud billing and API setup are required. The app enforces its own monthly character counter; usage outside this workspace is not included.
- **Offline fallback:** the installation includes an `espeak-ng` speech path. Voice quality differs from the neural options.

Changing provider may clear incompatible saved character voice selections. Check the chosen voices before rendering. Hindi captions require a Devanagari font and Pillow RAQM shaping; the renderer reports an error if these are missing.

## Cloudflare artwork for motion comics

Set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_WORKERS_AI_TOKEN` in the private `.env` and recreate the backend. The token needs access to Workers AI on the selected account. Provider limits and charges, if any, depend on your plan and usage. These credentials are not needed for illustrated stories.

## Scheduling and publishing

Configure a daily target, local posting times and an IANA time zone in the project. In automatic mode, eligible generated stories can move through the queue without a separate manual approval step. Manual mode lets the owner review and initiate publishing. The scheduler stores queued work, but a stopped host cannot process or publish until it is running again.

YouTube and Instagram connections are per project. When both are connected, the scheduler can queue a story to both platforms at the same slot. Account eligibility, quotas, network failures, and platform processing can still make actual publication times differ. Automatic retries do not blindly repeat a publication with an uncertain outcome: check the destination before using a retry control to avoid duplicates.

### YouTube

Enable the YouTube Data API for your Google Cloud project. Set `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`, or reuse `DRIVE_CLIENT_ID` and `DRIVE_CLIENT_SECRET`. Register the exact `YOUTUBE_OAUTH_REDIRECT_URI`; the private localhost default is `http://localhost:5175/api/factory/youtube/callback`. Connect the intended channel from each project's settings. A Drive connection alone does not authorize publishing.

The Performance tab can show available metrics for publications recorded in this workspace. For additional YouTube Analytics, enable the YouTube Analytics API and use **Connect analytics** to authorize the same channel. Metrics can be delayed or unavailable, and platform API quotas apply.

### Instagram

Use an Instagram professional account and a configured Meta app. Set `INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET`, `INSTAGRAM_OAUTH_REDIRECT_URI`, and `FACTORY_PUBLIC_SITE_URL`. The latter must be the externally reachable HTTPS origin; Meta needs to fetch the video through a temporary link. Register the exact callback ending in `/api/factory/instagram/callback` in Meta's app settings.

`INSTAGRAM_CONFIG_ID` is optional and selects the Facebook Login for Business configuration flow when set; without it, the implementation uses Instagram authorization. Configure the permissions and app roles appropriate to that flow. Development-mode testing and live use have different Meta eligibility requirements. Connect the intended Instagram account in each project.

## Gaming clip projects

Add one or more YouTube video URLs to a gaming project and set a minimum predicted score from 0 to 100. The pipeline processes the sources and queues qualifying clips for YouTube when the project is configured for publishing. Source processing can fail because of access restrictions, cookies, network errors, or upstream availability. Score is an estimate and does not guarantee that a clip contains the desired player, fight, or moment. Only process content you have permission to use.

This private factory queue is separate from the inherited [cloud-mode autopilot](architecture/autopilot.md).

## Operations

The queue and project data are persisted on the host; back up the associated Docker volumes and connection settings before migrating. Never publish credentials or access tokens. Render and source files need sufficient free space, and longer sources can require substantial CPU, memory, and time. Automatic generation can stop on an error, so monitor project status and retry after resolving it.

Mechanical validation can detect some failures, such as missing audio or invalid video, but it cannot assess humor, pronunciation, visual quality, factual accuracy, or monetization eligibility. Platform data and performance feedback are incomplete and do not predict virality.
