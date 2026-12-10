# Code provenance

This note records source-code history relevant to the research paper. It is not a dataset or a collection of the study's results.

| Stage | Description |
|---|---|
| `study-v1.0`, frozen 2026-08-30 (methodology 2.6) | An early frozen version; it was superseded by later development. |
| Earlier unsaved version | Used for pages 1–26 of the study. This source was not preserved, so its exact version cannot be recovered. |
| Preserved study version of `citation_auditor.py`, dated 2026-10-13 08:51 (methodology 2.25, resolver 3.1.0, file header 3.0.0) | Used for pages 27–125. |
| Source file in this repository | Same executable source as the preserved study file, with release-only comment wording changes. |

## Source fingerprints

**Preserved study file SHA-256** (before release-only comment cleanup):

```text
d44d4a8e66b807e40dcc75fc2b687d499084a65d695d899c976694f1ad6e692d
```

**Current repository file SHA-256**:

```text
2681564c1d5f601bcdad2d053213a8cc952493dab09217189ed67830ba864396
```

The two files differ only in comment text. Their parsed Python abstract syntax trees are identical; no executable statements, string literals, functions, parameters, constants or algorithms were changed. The original study-file fingerprint is retained above so the provenance record is not lost.

The methodology-version field in the study records is 2.25. It does not identify the unsaved code used for pages 1–26.

This repository is organized for new users to run their own audits. It intentionally excludes the author's page lists, study data, validation labels, model outputs, run logs, caches and generated reports.
