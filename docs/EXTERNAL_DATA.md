# External Data, Registries, and Licensing

[English](EXTERNAL_DATA.md) | [简体中文](EXTERNAL_DATA.zh-CN.md)

External data is governed by machine-readable catalogs, manifests, and license terms. A digest establishes content identity, not permission or scientific authority.

## Separate stores

- BADA and civil reference data: `FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/`; Git-ignored and excluded from distributions.
- Public UAS evidence: `Home.security.user_state_directory()/uas-public-data`, optionally replaced by a private `--state-root`.
- Raw and normalized observations: the user-state observation lake described in [Observation Data](observation-data.md).

These stores have different licenses, manifests, and runtime roles. Data does not gain authority by being copied between them.

## BADA source roles and trust

The BADA registry identifies `sourceId + family + version` and assigns `runtime-authority`, `reference-only`, `external-oracle`, or `dummy-only`. Only runtime-authority is eligible for model execution. Reference-only material may support inventory, coverage, fingerprints, or comparison. An external oracle is not ground truth. Dummy data cannot support a real-aircraft claim.

The authoritative source catalog is [`external-data-sources.json`](external-data-sources.json). Its NASA NATS, KAU-TBOSim, BlueSky, and Bird Strike entries are reference-only; several declare no repository license while bundled or copied BADA payload remains upstream-restricted. Under this project’s fail-closed data-manager policy, unknown or absent license terms are treated as not authorized, so automated acquisition, runtime use, derivation, and redistribution are refused; actual rights are determined by the applicable licenses and law. Repository licenses do not automatically cover bundled BADA data.

Locally licensed BADA runtime data remains under the applicable EUROCONTROL terms. It is not committed, packaged, or emitted in validation artifacts. Permitted reports contain logical identities, hashes, aggregate residuals, status, and provenance, not coefficients, tables, recoverable inputs, or absolute local paths.

## Acquisition and manifests

The external-data manager fetches only allowlisted ordinary Git blobs and rejects symlinks, submodules, path traversal, and overlapping mappings. `GITHUB_TOKEN` is used only for GitHub API access and is not written to artifacts.

```sh
python scripts/manage_external_data.py fetch --project-root . --dry-run
python scripts/manage_external_data.py fetch --project-root . --source nasa-nats
python scripts/manage_external_data.py manifest --project-root .
python scripts/manage_external_data.py verify --project-root .
```

The lock manifest records pinned revisions, relative paths, byte counts, and SHA-256. Machine files, not copied documentation statistics, determine the current inventory.

## Registry, catalog, resolver, and overlay

`Home.Data` provides fail-closed catalog, selection, resolver, and immutable descriptor abstractions. Registries define source identity and role; catalogs describe selectable datasets; resolvers bind local paths; overlays modify only allowlisted records when both base and old-value digests match. A conflict is not treated as an automatic version update. Scenario selection is defined by the [scenario-v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json).

```sh
PYTHONPATH=FlightDynamics python scripts/validate_bada_data_registry.py --help
PYTHONPATH=FlightDynamics python scripts/validate_performance_references.py --help
PYTHONPATH=FlightDynamics python scripts/validate_pybada_reference.py --help
```

pyBADA executes only from caller-approved local code whose expected commit or source-tree digest matches. Process isolation provides environment hygiene only unless a real sandbox adapter is supplied. Its cross-version outputs are external-oracle evidence, not a correctness verdict.

## Public observation licenses

Civil observation sources are governed by [`civil-observation-data-sources.json`](civil-observation-data-sources.json): ADSBiq is ODbL-1.0 with attribution to the ADSBiq feeder network; the pinned Mictronics catalog is ODC-By-1.0. UAS sources are governed by [`uas-public-data-sources.json`](uas-public-data-sources.json). Redistribution and derivatives must satisfy the linked license text and attribution requirements.

Reference comparison can establish provenance, coverage, identity, or model-to-model consistency. Only independent observational evaluation with adequate frozen splits, uncertainty, and established thresholds can support a reality-accuracy claim; the current civil release does not meet that boundary.
