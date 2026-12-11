# OpenShorts dashboard

The dashboard is the React/Vite frontend for the OpenShorts workspace. It contains the clip workflow, editor, content-factory projects, publishing settings, and library views. The backend and renderer are separate services.

For the complete authenticated single-owner stack, follow the [private workspace guide](../docs/private-workspace.md). For development with all three services, run `docker compose up --build` from the repository root and open <http://localhost:5175>.

Frontend development commands (Node.js 20, matching CI):

```sh
cd dashboard
npm ci
npm run dev
npm run lint
npm run build
```

The Vite development server needs an accessible backend for API-backed features. A frontend-only build does not start the backend, renderer, or background publishing workers. Do not treat the development server as an authenticated production deployment.
