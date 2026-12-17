# Credits

Append-only. Every third-party library, asset, dataset and API is listed here with its licence,
in the same pull request that adds it.

## Libraries

| Name | Licence | Purpose |
|---|---|---|
| react, react-dom | MIT | UI runtime (web) |
| react-router-dom | MIT | Routing for dashboard |
| maplibre-gl | BSD-3-Clause | Map rendering (behind MapView): simulator location picker and dashboard live map |
| msw | MIT | Mock Service Worker: GraphQL mocks for simulator |
| graphql | MIT | Peer dependency of msw GraphQL handlers |
| vite, @vitejs/plugin-react | MIT | Web build/dev server |
| vitest, jsdom | MIT | Web unit tests |
| @testing-library/react, jest-dom, user-event | MIT | Component tests |
| typescript | Apache-2.0 | Type checking |
| eslint, @eslint/js, typescript-eslint, eslint-plugin-react-hooks, eslint-plugin-jsx-a11y | MIT | Linting |
| @types/react, @types/react-dom | MIT | Type definitions |
| aws-amplify (v6) | Apache-2.0 | Cognito sign-in and AppSync GraphQL/subscriptions client for the simulator |

## Data, maps and APIs

| Name | Licence / terms | Purpose |
|---|---|---|
| Open-Meteo | CC BY 4.0 data | Patna zone weather forecasts |
| Amazon Location Service Maps (Standard style) | AWS service terms; map data attributions shown on the map by the style | Dashboard base map |

## Fonts, icons and assets

| Name | Licence | Purpose |
|---|---|---|

## AI tools used to build Garmahat

- **Claude Code** (Anthropic): orchestrator on Claude Opus 5.5 (planning, review, merging, deploys); worker on Claude Sonnet 5.5 (web apps).
- **OpenAI Codex** (CLI): backend and infrastructure workers. Models used are recorded here as they are used.
- **Paradev**: multi-agent orchestration (one Git worktree per task).
- **AWS API MCP server**: read-only AWS checks by the orchestrator.
- **Claude and ChatGPT chat assistants**: planning and the design document before the event.

## Backend, infrastructure and CI

| Name | Licence | Purpose |
|---|---|---|
| Python 3.13 | PSF-2.0 | Backend and Lambda runtime |
| uv | MIT OR Apache-2.0 | Workspace, locking and local Linux wheel installation |
| uv_build | MIT OR Apache-2.0 | Backend package builds |
| Pydantic | MIT | Typed contract validation |
| datamodel-code-generator | MIT | Generate Pydantic v2 models from JSON Schema |
| Ruff | MIT | Python linting and formatting |
| pytest | MIT | Python test runner and fixtures |
| python-ulid | MIT | Sortable simulator message and channel event identifiers |
| boto3 | Apache-2.0 | AWS Lambda clients, smoke authentication and DynamoDB Local tests |
| botocore | Apache-2.0 | SigV4 signing, presigned uploads and client errors |
| jsonschema | MIT | Draft 2020-12 schema and example validation |
| strands-agents | Apache-2.0 | Structured extraction using a Strands Agent and BedrockModel |
| Playwright (@playwright/test) | Apache-2.0 | Headless-browser UI smoke test of the deployed simulator (orchestrator only) |
| referencing | MIT | Offline JSON Schema reference registry |
| rfc3339-validator | MIT | Validate date-time formats in contract examples |
| graphql-core | MIT | Compile the AppSync schema in tests |
| Node.js | MIT | CDK and web tooling runtime |
| npm CLI | Artistic-2.0 | Infrastructure dependency installation and scripts |
| TypeScript | Apache-2.0 | Strict infrastructure type checking |
| @types/node | MIT | Node.js types for infrastructure |
| tsx | MIT | Execute the TypeScript app locally |
| aws-cdk | Apache-2.0 | CDK command line |
| aws-cdk-lib | Apache-2.0 | Stack definitions and template assertions |
| constructs | Apache-2.0 | CDK construct tree |
| eslint | MIT | Infrastructure linting |
| @eslint/js | MIT | Recommended JavaScript rules |
| typescript-eslint | MIT | TypeScript parsing and lint rules |
| Vitest | MIT | CDK test runner |
| Podman | Apache-2.0 | Run DynamoDB Local for development |
| Amazon DynamoDB Local | DynamoDB Local License Agreement | In-memory test database |
| Gitleaks | MIT | Scan commit history for secrets |
| actions/checkout | MIT | CI repository checkout |
| actions/setup-node | MIT | CI Node.js and npm cache setup |
| astral-sh/setup-uv | MIT | CI uv and Python setup |
| Corepack | MIT | Enable pnpm for the optional web build |
| pnpm | MIT | Install and build web workspace packages in CI |
| qrcode (+ @types/qrcode) | MIT | Dashboard: QR code for a volunteer's one-time sign-in link |
