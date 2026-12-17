# Credits

Append-only. Every third-party library, asset, dataset and API is listed here with its licence,
in the same pull request that adds it.

## Libraries

| Name | Licence | Purpose |
|---|---|---|
| react, react-dom | MIT | UI runtime (web) |
| react-router-dom | MIT | Routing for dashboard |
| maplibre-gl | BSD-3-Clause | Map rendering for simulator location picker (behind MapView) |
| msw | MIT | Mock Service Worker: GraphQL mocks for simulator |
| graphql | MIT | Peer dependency of msw GraphQL handlers |
| vite, @vitejs/plugin-react | MIT | Web build/dev server |
| vitest, jsdom | MIT | Web unit tests |
| @testing-library/react, jest-dom, user-event | MIT | Component tests |
| typescript | Apache-2.0 | Type checking |
| eslint, @eslint/js, typescript-eslint, eslint-plugin-react-hooks, eslint-plugin-jsx-a11y | MIT | Linting |
| @types/react, @types/react-dom | MIT | Type definitions |

## Data, maps and APIs

| Name | Licence / terms | Purpose |
|---|---|---|
| MapLibre demo style (demotiles.maplibre.org) | Free demo style, Natural Earth public-domain data | Placeholder basemap for simulator v0; replace with Amazon Location |

## Fonts, icons and assets

| Name | Licence | Purpose |
|---|---|---|

## AI tools used to build Garmahat

- **Claude Code** (Anthropic): orchestrator on Claude Opus 5.5 (planning, review, merging, deploys); worker on Claude Sonnet 5.5 (web apps).
- **OpenAI Codex** (CLI): backend and infrastructure workers. Models used are recorded here as they are used.
- **Paradev**: multi-agent orchestration (one Git worktree per task).
- **AWS API MCP server**: read-only AWS checks by the orchestrator.
- **Claude and ChatGPT chat assistants**: planning and the design document before the event.
