# Pilot dependency review

Run `python scripts/licenses.py` in the installed environment. It checks pinned Python versions and reads declared licenses from installed Python metadata and both npm lockfiles. The generated inventory at `outputs/licenses.json` lists ecosystem, package, version and license metadata. The check fails if a record lacks a declaration. Updating a lockfile or changing a platform can change the count. The Windows pilot recorded 92 Python entries, 131 frontend records and 118 JavaScript scanner records. npm includes optional packages for other platforms and build tools.

## Items to review before redistributing binaries

| Component | Declared license or source | Review item |
|---|---|---|
| psycopg and psycopg-binary | LGPLv3 | Check bundled libraries and distribution of the driver |
| Sharp and libvips variants | Includes LGPL-3.0-or-later | Inspect the exact native binary shipped for the target platform |
| Lightning CSS, meteorjson, certifi | Includes MPL-2.0 | Track upstream files and any local changes |
| Geist and Geist Mono | OFL-1.1 | Preserve font notices with distributed fonts |
| caniuse-lite | CC-BY-4.0 | Check attribution for any shipped data |
| [Gitleaks](https://github.com/gitleaks/gitleaks/blob/v8.24.3/LICENSE) | MIT | Scanner executable copied from the upstream image |
| [Qdrant](https://github.com/qdrant/qdrant/blob/v1.15.4/LICENSE) | Apache-2.0 | Separate database container |
| [PostgreSQL](https://www.postgresql.org/about/licence/) | PostgreSQL License | Separate database container |
| [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) | Apache-2.0 on model card | Weights downloaded separately for local retrieval |

This inventory is a metadata check. It does not audit every OS package, bundled native library, scanner Python dependency or image layer. Before distributing images, inventory those layers for the exact built digests, collect the corresponding notices and review license obligations. Keep third-party licenses separate from the owner's license for original project code. No public distribution was performed as part of the pilot.
