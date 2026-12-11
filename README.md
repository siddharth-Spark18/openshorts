# OpenShorts

OpenShorts is a self-hostable workspace for turning longer videos into vertical clips and producing original short-form stories. It brings project settings, video generation, a clip editor, publishing queues, and performance information together in one dashboard.

This repository includes work inherited from the original OpenShorts project as well as the private workspace and content factory described here. The private deployment is intended for a single owner; it is not a ready-made multi-tenant hosting service.

## What you can do

- **Clip videos:** submit a video file or a supported URL, find candidate moments, create vertical clips, adjust the edit, and download finished videos. Source access, transcription quality, scoring, and processing time depend on the video and configuration.
- **Create story projects:** generate workplace skits, mystery stories, or custom stories using a project's creative direction. Select English or Hindi, configure characters, voices, scenes, captions, music, and the visual style supported by that project type.
- **Schedule publishing:** connect YouTube and, for supported story projects, Instagram. Choose manual or automatic publishing, a daily target, and project-specific times and time zone. The host must be running for automatic work to run.
- **Create a gaming clips queue:** submit YouTube URLs to a gaming project and set a minimum predicted score. Qualifying clips can enter that project's YouTube publishing queue. A predicted score is an estimate, not a guarantee of quality or reach.
- **Review project performance:** see available metrics for publications recorded by the workspace. Some YouTube analytics require a separate authorization and API access; platform limits and reporting delays apply.
- **Keep a clip library:** finished clips are stored in a persistent local library, with optional Google Drive folder backup.

See [Content factory](docs/content-factory.md) for feature details, supported styles, and account connections.

## Get started: private workspace

You need Docker with Compose, adequate free disk space, and a host that stays on for scheduled work. The first build downloads application dependencies and voice models and can take a while. Rendering and transcription are CPU- and memory-intensive; capacity and processing time depend on the source and chosen settings.

```sh
git clone <your-repository-url>
cd openshorts
cp .env.example .env
# Set OWNER_PASSWORD and, for AI-assisted features, GEMINI_API_KEY in .env.
docker compose -f docker-compose.private.yml up --build -d
```

The private stack binds its dashboard to `127.0.0.1:5175`. On the same machine, visit <http://localhost:5175>. For a remote host, forward the port over SSH:

```sh
ssh -N -L 5175:127.0.0.1:5175 YOUR_SSH_USER@YOUR_HOST
```

Then open <http://localhost:5175> on your computer. Set `ENABLE_MITHI=1` in `.env` **before building** if you want the local Hindi voice option. Other integrations need their own credentials and account setup; copying `.env.example` alone does not enable them.

Read the [private workspace guide](docs/private-workspace.md) before exposing the application, configuring callbacks, upgrading, or managing the persistent volumes. A public deployment needs a secure HTTPS setup; changing the hostname also requires updating registered OAuth callbacks.

## Configuration overview

| Feature | Configuration |
| --- | --- |
| Owner access | Set `OWNER_PASSWORD` in `.env`. |
| AI-assisted ideas, scripts, and clip selection | Set `GEMINI_API_KEY`; availability and provider quotas apply. |
| Local English voices | Kokoro is installed in the Docker image. |
| Local Hindi voices | Set `ENABLE_MITHI=1` before building; select Mithi in the project settings. |
| Optional cloud voices | Configure Google Cloud Text-to-Speech credentials and choose Google voices. |
| Motion-comic artwork | Configure `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_WORKERS_AI_TOKEN`; the local illustrated style does not require them. |
| YouTube publishing | Configure a Google OAuth client, YouTube Data API and the matching callback; connect each project to its channel. |
| Instagram publishing | Configure a Meta app, a professional account, the matching callback and a publicly reachable HTTPS origin. |
| Drive backup | Configure Google Drive and Picker credentials and choose a folder in the dashboard. |

See [.env.example](.env.example), [private workspace setup](docs/private-workspace.md), and [content factory setup](docs/content-factory.md) for exact variable names and limitations. Credentials are secrets: keep `.env`, OAuth tokens, and exported cookies out of version control.

## Development and tests

The default `docker-compose.yml` is a development stack; it is separate from the authenticated private deployment:

```sh
docker compose up --build
```

The dashboard is at <http://localhost:5175>. For frontend-only commands, see [dashboard/README.md](dashboard/README.md). CI runs backend tests with `python -m pytest tests/ -q` and runs the dashboard lint and build; some tests need additional dependencies, FFmpeg, or PostgreSQL. See [.github/workflows/ci.yml](.github/workflows/ci.yml) for the test environment.

## Documentation

- [Private workspace: deployment, storage, Drive and YouTube sources](docs/private-workspace.md)
- [Content factory: projects, rendering, voices and publishing](docs/content-factory.md)
- [Clip selection](docs/architecture/clip-selection.md)
- [Clip layouts and reframing](docs/architecture/layouts-and-reframing.md)
- [Job processing and deployment](docs/architecture/jobs-and-deploys.md)
- [Upstream cloud-mode autopilot](docs/architecture/autopilot.md) — a different system from the private content factory
- [Agent access and integrations](docs/architecture/agent-access.md)

Some architecture and integration documents describe optional inherited cloud-mode components rather than the private workspace. Verify their requirements before deploying them.

## Responsible use and limitations

Only process and republish content you have permission to use. Platform API access, account eligibility, quotas, credentials, and network availability affect generation and publishing. Automated scores and metadata cannot guarantee reach or monetization. Verify backups and review output as appropriate for your use case.

## License and attribution

OpenShorts originates from the upstream OpenShorts project. See [LICENSE](LICENSE) and [NOTICE](NOTICE). **The license is not uniform across this repository:** `cloud/` has a separate commercial license; consult [cloud/LICENSE](cloud/LICENSE) before using or redistributing those files. Check the licenses and terms of third-party models and services independently.
