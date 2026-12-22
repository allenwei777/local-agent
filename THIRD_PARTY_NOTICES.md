# Third-Party Notices

local-agent is released under the [MIT License](LICENSE). It depends on third-party
open-source packages, each governed by its own license. This file summarizes direct
dependencies for review; transitive dependencies are resolved by
`backend/requirements*.txt`, `frontend/package-lock.json` and each package's metadata.
Model weights are not bundled; downloading or using a local model is subject to the
model publisher's license.

## Backend (Python)

| Package | License | Used for |
| --- | --- | --- |
| fastapi | MIT | HTTP API |
| uvicorn | BSD-3-Clause | ASGI server |
| httpx | BSD-3-Clause | HTTP client / Ollama calls |
| pydantic | MIT | Data schemas |
| pydantic-settings | MIT | Configuration |
| python-multipart | Apache-2.0 | Upload forms |
| pypdf | BSD-3-Clause | PDF text extraction |
| lancedb | Apache-2.0 | Vector index |
| mistune | BSD-3-Clause | Markdown rendering helper |
| python-frontmatter | MIT | Markdown front matter |
| pytest | MIT | Tests |
| pytest-asyncio | Apache-2.0 | Async tests |
| ruff | MIT | Lint |

## Frontend (npm)

| Package | License | Used for |
| --- | --- | --- |
| react / react-dom | MIT | UI runtime |
| antd | MIT | UI components |
| @ant-design/icons | MIT | Icons |
| react-router-dom | MIT | Routing |
| zustand | MIT | Client state |
| react-markdown | MIT | Markdown rendering |
| remark-gfm | MIT | GFM support |
| remark-math / rehype-katex / katex | MIT | Math rendering |
| rehype-highlight | MIT | Code highlighting |
| typescript | Apache-2.0 | Type checking / build |
| vite | MIT | Build tool |
| @vitejs/plugin-react | MIT | React plugin |
| vitest | MIT | Frontend tests |
| @types/react / @types/react-dom | MIT | Type definitions |

## Browser extension

The MV3 extension in `browser-extension/` uses browser APIs only and has no third-party
runtime dependencies.

## Compatibility

Direct dependencies use permissive licenses (MIT, BSD-2/3-Clause, Apache-2.0, ISC)
compatible with redistribution under MIT. When adding or upgrading a direct dependency,
update this summary if the set or license changes. This is a summary, not legal advice;
consult package metadata and license texts for exact terms.
