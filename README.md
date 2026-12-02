# NOVA — Antigravity M1 Context Pack

This folder is the planning/context baseline for the NOVA desktop assistant. It is intentionally not yet the implemented application.

## How to use

1. Extract this pack to `D:\dev\nova` (or another short path on a drive with adequate free space).
2. Open the extracted folder as the Antigravity workspace.
3. Ask Antigravity to read `M1-KICKOFF-PROMPT.md` and all files under `docs/` before changing anything.
4. The PRD, System Architecture, Implementation Blueprint and Decision Register are the product/architecture source of truth. The M0 validation reports are evidence of the local environment and Qwen tests.
5. Antigravity should initialise Git in this folder and preserve the planning documents. It should not overwrite them casually; implementation-specific changes should be recorded in new documents or proposed for review.

## Important known facts

- Target first platform: Windows 11, with platform adapters for future Linux/macOS support.
- Desktop architecture: Tauri 2 + Rust + React + TypeScript; Python intelligence service; Ollama model adapter.
- Verified local model: `qwen3.5:9b`, Q4_K_M, 9B parameters, vision/tools/thinking capabilities reported by `ollama show`.
- Verified Qwen tool calling and mock tool-result round-trip (M0.1/M0.2).
- Environment M0.3: READY FOR M1. See the report for exact versions, tests, caveats and disk footprint.
- Budget: target ₹0. Paid services/APIs are disabled by default and require explicit user approval. Do not purchase anything.
- Recommended repository path: keep it short, e.g. `D:\dev\nova`, due to an MSVC linker path sensitivity observed in the environment report.

## Folder map

- `docs/planning/` — product and architecture source-of-truth documents.
- `docs/validation/` — M0.1, M0.2 and M0.3 validation evidence.
- `scripts/` — safe local validation scripts; no production automation tools.
- `M1-KICKOFF-PROMPT.md` — task instructions for starting M1.
