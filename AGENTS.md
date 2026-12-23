# AGENTS.md

Rules for agents working in this repository. The normative source is `spec/BTV-LEDGER-STD-001.md`.

## MUST

- Keep the core pure: no network, no database driver, no file I/O in the core package. Stores are adapters behind interfaces.
- Use `pydantic>=2,<3` as the only runtime dependency of the core.
- Reject `float` anywhere in canonical serialization. Use `int` or a decimal string.
- Keep entries Zero-PII by structure: closed vocabularies, opaque references, a shallow `metadata` object.
- Keep the ledger append-only: no `UPDATE`, no `DELETE`, no `TRUNCATE` in code or SQL for ledger tables.
- Keep the standard and the schemas in strict parity: a change to one is a change to the other in the same pull request.
- Write all files in English, concise, with no placeholders such as TBD.
- Use only synthetic examples.
- State only technical integrity claims. Keep the boundary clear: the package defines contracts and verification, the host owns authentication, secrets, storage and retention.

## MUST NOT

- Import code from `btv-qr`, `btv-sync` or `btv-guard`.
- Store prompts, messages, model outputs, names, e-mails, phones, document numbers or free text in an entry.
- Claim legal, notarial, LGPD, ISO 42001 or EU AI Act certification.
- Include real client or tenant names, slugs, hostnames, IP addresses, credentials or real CRM codes.
- Create a tag or publish a package before the Stage 4 release criteria are met.
- Make `UPDATE` or `DELETE` grants to the application role.

## Workflow

One stage per pull request. Open the pull request without merging and wait for review and green CI.
