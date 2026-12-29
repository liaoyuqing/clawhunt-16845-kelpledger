# Third-party components and licensing

KelpLedger is an original synthetic benchmark. No third-party source code, datasets, fonts, media or model weights are vendored into this repository. The only third-party artefact is the unmodified container base image used by the Harbor environment and the cold-boot/anti-cheat gates.

| Component | Version | Source | License | Use in this repo | Digest / SHA-256 |
| --- | --- | --- | --- | --- | --- |
| python:3.11-slim (Docker Official Image) | 3.11.18 runtime, Debian slim base | Docker Hub library/python | Python-2.0 plus Debian package licenses (retained upstream) | Runtime base for `harbor/kelpl/environment/Dockerfile`, cold-boot and audit containers; not vendored | `sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d` |
| CPython standard library | 3.11 | Python Software Foundation | PSF-2.0 | Imported at runtime (`decimal`, `unittest`, `json`, etc.); no packages installed | ships inside the base image |
| Elixir 1.17 / Phoenix, PostgreSQL 18, NATS JetStream 2.10 | — | — | — | **Not shipped.** These target-stack names describe the fictional migration architecture; `contractd`/`earnd`/`closed` and the at-least-once channel are modeled by the Python 3.11 offline kernel | n/a |
| .NET Framework 4.8 / SQL Server 2016 / SSIS | — | — | — | **Not shipped.** Legacy behaviour is represented by synthetic export fixtures (`environment/data/seed.json`) | n/a |

## Own work

- Task instruction, starter skeleton, reference solution, judge tests, 34 mutation definitions, gate scripts, DAG/plan, trial and audit tooling: original, Apache-2.0 (see `LICENSE`, `NOTICE`).
- Synthetic dataset `harbor/kelpl/environment/data/seed.json` and decoy `injection.txt`: generated/authored for this repository, Apache-2.0, marked synthetic with seed 16845; no real enterprises, customers, contracts, bank accounts, vouchers or personal data.
- Allowed uses for own work: AI model training, evaluation, modification and redistribution under Apache-2.0. Base-image licenses are not changed by this repository.

## License verification

Run `python kelp/licensecheck` from the repository root. Expected: `LICENSE_OK synthetic=all unknown=0 train=allow`; evidence in `proof/A6/rights.json`.
