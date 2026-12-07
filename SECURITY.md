# Security Policy

## Reporting a problem

Please report security problems privately. Do **not** open a public issue.

1. Go to https://github.com/bhav09/aurex-sdk/security/advisories/new and open a private advisory, or
2. Email the maintainers listed on the GitHub profile of [@bhav09](https://github.com/bhav09).

What to include: the version (`pip show aurex-sdk` or `npm ls aurex-sdk`), steps to reproduce, and what you think the impact is.

What to expect: a first reply within 3 working days, a fix or a clear plan within 14 days for confirmed issues, and credit in the release notes if you want it.

## Supported versions

Only the latest minor release gets security fixes (`0.6.x`). Upgrade with `pip install -U aurex-sdk` or `npm update aurex-sdk`.

## What Aurex promises

| Promise | How it is enforced |
| --- | --- |
| Prompts and replies never leave your servers by default | Aurex runs inside your process. The ledger stores SHA-256 hashes only. Cloud sync is off unless you turn it on. |
| A bug in Aurex cannot crash your LLM call | Every hook is wrapped so it fails open. Only an intentional `AurexBlocked` or budget error can stop a call. |
| No hidden network calls | The SDK makes no calls on its own except the optional cloud sync you configure. |
| Optional encryption | Set `AUREX_ENCRYPTION_KEY` to also store AES-GCM encrypted prompt text. |
| Auditable log | `aurex compliance` shows a SHA-256 hash chain over the ledger so edits can be detected. |

## Supply chain

- Dependencies are watched by Dependabot, and pull requests are checked by CI on every push (`.github/workflows/ci.yml`).
- Every published GitHub release gets a CycloneDX SBOM (`.github/workflows/sbom.yml`) attached as a release asset.

## What is out of scope

- Problems in a model provider's own service.
- Misconfiguration, for example turning on `AUREX_ENCRYPTION_KEY` and then losing the key.
- Denial of service that needs you to run untrusted code inside your own process.
