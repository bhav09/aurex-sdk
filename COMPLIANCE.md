# Is Aurex Compliant? A Plain-English Guide

**Short answer:** Aurex is built so that sensitive data stays with you. That makes compliance easier. It is **not** a certification.
No law or standard certifies a library. Your company is certified. Aurex gives you the evidence and the controls to show an auditor.

## 1. What data goes where?

| Data | Where it lives | Leaves your servers? |
| --- | --- | --- |
| Prompts and replies | Only in memory while the call runs | **No.** Aurex stores SHA-256 hashes, never the text |
| API keys | Your environment | **No.** Aurex never reads or stores them |
| Token counts, cost, model, provider | Local ledger file (`.aurex/ledger.jsonl`) | Only if you turn on `cloud_sync` |
| Guard events (what was blocked and why) | Local ledger file | Only if you turn on `cloud_sync` |

Aurex has **no telemetry**. It does not phone home.

## 2. How this helps with common rules

| Rule | Why Aurex is easier to approve | What you still own |
| --- | --- | --- |
| GDPR, data residency | No personal data is sent to a third party by Aurex. Everything stays in your region. | Your model provider's own data handling. |
| HIPAA, PCI-DSS | No PHI or card data is copied into a vendor service by Aurex. | Business Associate Agreements with your model provider. |
| SOC 2, ISO 27001 | Spend limits, loop stops, and an audit trail are evidence of change and cost control. | Your wider controls. |
| EU AI Act, ISO 42001 | You can show which guardrail blocked which call and why. | Risk classification of your AI system. |

## 3. Get the audit evidence

```bash
aurex compliance --ledger .aurex/ledger.jsonl --out aurex-report.json
```

The report shows, with no prompt text:

1. **Spend:** total, wasted, by provider and model.
2. **Guard events:** each block, the reason code, and the workflow.
3. **Content check:** `pass` when no raw prompt or reply text was found in the ledger.
4. **Tamper evidence:** a SHA-256 hash chain head. Save it. Later, run
   `aurex compliance --verify-chain <saved head>` to prove the ledger was not edited.

The command exits with code 2 if raw text is ever found, so you can use it as a CI gate.

## 4. Settings that tighten things further

- Keep `cloud_sync` off (the default) for fully local operation.
- Set `AUREX_ENCRYPTION_KEY` only if you need encrypted prompt text for your own debugging.
- Use `storage_mode="memory"` on read-only systems so nothing touches disk.
- Run in CI with `AUREX_STRICT_DRIFT=1` so a breaking provider SDK change fails the build, not production.

## 5. What Aurex does NOT do

- It does not redact personal data inside prompts before they reach your model provider.
- It does not replace a security review, a DPA, or a BAA.
- It is not SOC 2 or ISO certified. Ask your auditor to review the evidence above.

See also [SECURITY.md](./SECURITY.md) for how to report a problem and our supply-chain practices.
