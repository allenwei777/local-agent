# Security Policy

local-agent is a single-user, local-first workbench in Developer Alpha. Security reports are welcome and handled on a best-effort basis; there is no bug bounty or guaranteed response SLA.

## Supported versions

Only the latest `main` branch and the latest tagged pre-release receive security fixes. Older commits and pre-release builds are not maintained.

## Reporting a vulnerability

Please report suspected vulnerabilities privately through GitHub Security Advisories:

1. Open the repository's **Security** tab and choose **Report a vulnerability**.
2. Describe the affected version or commit, environment (OS, Python/Node versions, models), reproduction steps, and impact.
3. Do not include real credentials, private documents, cookies, or personal data. Use synthetic examples.

Please do not disclose the issue publicly until a fix or mitigation is available. We aim to acknowledge reports within a reasonable period, but response times are not guaranteed.

## Security model and scope

- The app is designed for **one trusted user on one local machine**. The API binds to loopback (`127.0.0.1`) and has no user accounts, authentication, or multi-tenant isolation. Exposing it to an untrusted network is out of scope.
- Model inference, retrieval, chat history, and tool records stay local. The app has no telemetry or cloud API dependency at runtime.
- Chat and task-center tools are read-only (knowledge search/read, bounded arithmetic, optional port/system checks). Tool outputs and model answers are untrusted evidence, not permission grants.
- The **AI terminal** is an experimental, separately confirmed execution boundary. Confirmed commands run with the current account's privileges and are not sandboxed. Effect detection is heuristic, not a security proof.
- The optional browser extension is read-only and requires explicit per-site host permission. Tampering with the extension package or browser profile is out of scope.
- Reports about upstream dependencies, model hallucinations, or denial of service caused by intentionally huge local inputs are generally regular bugs or upstream issues, unless they cross a boundary above.
