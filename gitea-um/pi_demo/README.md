# Current Pi demo: source and verification index

This index records the current native **FPN + C E10** station. The older [Fast-CC demo](../palm_demo/README.md) remains intact for historical continuity.

The canonical source remains in the FYP repository rather than being duplicated here. The manifest pins commit `41b109788e3948a10501420195410e6f8b0c5a2b`. It is a reviewed source index, not a standalone deployable bundle or a list of every transitive dependency.

| Purpose | Canonical source |
| --- | --- |
| Entry point and operating instructions | [Station guide](../../code/rasp/fpn-c-e10-station.md), [station](../../code/rasp/fpn_c_e10_station.py) |
| Model definitions and strict local preflight | [Native models](../../code/rasp/frozen_fpn_c_e10.py), [preflight guide](../../code/rasp/fpn-c-e10-shadow.md) |
| Dependency specification | [Station requirements](../../code/rasp/requirements-fpn-c-e10.txt) |
| Camera and saved-photo lifecycle | [Camera adapter](../../code/rasp/capture_station.py), [station library](../../code/rasp/station_library.py) |
| Native station HTTP regression | [Synthetic station check](../../code/rasp/verify_fpn_c_e10_station.py) |
| Payment demonstration | [PalmPay run guide](../../demo/palmpay/README.md), [integration](../../demo/palmpay/docs/fpn-station.md) |
| Reproducible integration verification | [Recorded verification](../../demo/palmpay/docs/pilot-verification.md), [CI recipe](../../.github/workflows/palmpay.yml) |

Relative links work in the complete FYP repository. If only `gitea-um/` is copied to school Gitea, use the immutable GitHub URLs in [source-manifest.json](source-manifest.json); do not interpret broken parent-relative links as an included deployment package.

Only project source and aggregate/synthetic evidence belong in the school source package. Exclude live manifests, credentials, original/ROI images, local templates, feature vectors, participant-linked records, checkpoints, runtime directories, caches and dataset symlinks. Weights require a separate provenance and redistribution review.

See [the 1 December progress note](../minutes_note/progess%20notes/2026-12-01-pi-demo-and-cad.md) for the physical-device checks that remain.

