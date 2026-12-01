# Progress note | Raspberry Pi demo and enclosure CAD
**Date:** 1 December 2026  
**Project:** Contactless palmprint recognition  
**Milestone:** Integrated software demonstration and enclosure design prepared; physical-device acceptance remains outstanding.

## 1. Work completed
The project now has a Raspberry Pi-oriented capture and verification prototype, together with a CAD design for a compact camera-and-light enclosure. This is a demonstrable software and design milestone, not a claim that the assembled device has passed its recognition, latency or mechanical acceptance tests.

The current application uses a native FPN palm localizer and the C E10 recognizer. The older Fast-CC demonstration in [`palm_demo/`](../../palm_demo/README.md) is retained as historical work; it is not the current USB-camera/FPN station.

### Capture and verification
The [current station](../../../code/rasp/fpn-c-e10-station.md) provides camera preview, enrollment, review, a local photo library and verification. Enrollment separates a five-second preview from at least 60 seconds of active capture. The operator selects ten usable photo groups and explicitly confirms saving; the five highest-ranked groups form the initial verification template. Original image, rectified colour ROI and model-input ROI are kept paired to the same frame in local storage. The interface supports rejection, recapture and inspection rather than silently saving every frame.

The station uses only the latest pending frame and prevents stale inference work from being reused. It records the model version associated with a template and rejects incompatible templates. UVC-camera support preserves the camera's original JPEG while using a smaller preview/recognition image. The device path and supported capture resolution must still be checked on the actual camera.

### Demonstration integration
The [PalmPay application](../../../demo/palmpay/README.md) connects the capture station to a counter interface and a phone-sized wallet interface. Enrollment, template confirmation, wallet binding, a simulated purchase and matching receipt references have been exercised through the actual HTTP services and embedded station page, using generated camera frames and replacement models.

All funds are simulated. This is not a live payment system, liveness detector or validated security product. The default recognition threshold is a demonstration setting, not a calibrated deployment threshold.

The demonstrated operator/customer sequence was:

1. Create a customer at the counter and prepare the server-assigned enrollment and hand.
2. Open the native capture page inside the counter interface. The assigned hand remains fixed, avoiding a mismatch between the outer application and station.
3. Start the camera and wait through the five-second preview and 60-second active capture period. The recorded browser run did not accelerate this clock.
4. Select ten photo groups, review them and explicitly confirm saving. The station preserves the original/ROI pairing and binds the saved template back to the wallet.
5. Sign in using the phone-sized interface. In the recorded synthetic scenario, the initial balance was simulated MOP 500.00.
6. Create a simulated MOP 25.00 order and authorize through the station endpoints. Both screens show the same receipt and the balance becomes MOP 475.00; refreshing preserves the receipt.

The integration work also addressed cancellation, leaving and resuming enrollment, duplicate binding/settlement, lost save replies, station outage/retry and authenticated-cache cleanup. These are demonstrated software reliability paths, not evidence that an unknown live palm will be recognized correctly. The current native station is **PyTorch**, not the legacy optional ONNX landmark route.

### Enclosure CAD
The selected design is **Pocket 08 KIT20-R2S**, superseding KIT20, R2 and the earlier Pocket print packages. It is intended for the Pi 5 with its fan, an OV5693 USB autofocus camera and the OK65 ring light. R2S removes the large temporary nut-support fixture and push rod; the revised optical lid makes the nut-starting operation accessible from outside. The print order contains eight pieces, including the retained assembly aid. The hardware plan uses six pairs of headed M3×8 screws and M3 nuts, plus the ring light's original clamps.

The prepared print package, design/check package and offline walkthrough are listed in the [CAD release record](../../hardware/pocket08-kit20-r2s/README.md). This commit records their checksums but does not publish the binary attachments. The source archive contains the eight CAD scripts and required reference geometry, not just renderings. The delivered lid was regenerated from source and its STL matched the selected print file byte-for-byte.

The design developed through several concrete corrections: Pocket 05/06 matched the selected camera, lamp and actual fan/power-adapter shape; Pocket 08 removed the large wraparound cable cover; P3 R1 revised the shared mount; KIT20/R2 standardized the six screw/nut pairs and addressed first-turn nut support; R2S replaced the bulky camera assembly aids with side-entry nut channels. The [dated design record](../../hardware/pocket08-kit20-r2s/CHANGELOG.md) distinguishes these historical decisions from the current eight-part release. Superseded files are not offered as competing print choices.

Digital clearance checks and assembly illustrations are not measurements of the delivered parts. Physical printing, fit, screw reach, camera focus, illumination and powered thermal/electrical operation have not been established by this note.

## 2. Evidence and validation boundary
The source review is pinned to FYP commit [`41b1097`](https://github.com/2646044472/fyp/commit/41b109788e3948a10501420195410e6f8b0c5a2b).

| Check | Evidence | What it establishes |
| --- | --- | --- |
| Capture-to-wallet software integration | [Recorded 30 November verification](../../../demo/palmpay/docs/pilot-verification.md) | Actual station/backend/UI paths worked with generated frames and substitute models. |
| Automated remote checks | [GitHub Actions run 46369495632](https://github.com/2646044472/fyp/actions/runs/46369495632), both `pilot` and `station-integration` jobs successful | The checked-in software passed the configured build, backend, browser and integration gates. |
| Retained demo scheduler, rechecked 1 December | Four `palm_demo` frame-scheduler unit tests passed under Python 3.12.14 | Latest-only scheduling, cancellation, retry delay and expired-frame handling on synthetic timestamps in the historical demo; not a substitute for the current native station tests. |
| Evaluation accounting, rechecked 1 December | Paired-outcome self-test passed; coverage-policy example executed | Missing attempts remain visible and recognition rank is distinct from the acceptance decision. |
| CAD replay, rechecked 1 December | Selected lid STL and two QA JSON files reproduced byte-for-byte from the included source | Reproducible digital geometry and model-based access checks; not physical assembly. |
| CAD package consistency, rechecked 1 December | Eight STLs match across all three delivered ZIP variants; independent binary/edge checks pass | The selected print and design packages contain the same geometry. This is not a self-intersection, slicer or printability proof. |

The local software rechecks used byte-verified source files from the pinned commit. They did not use palm images, model weights, a camera or a Pi. Full training and native-model recovery checks were not rerun for this note. This update therefore does **not** establish new Rank-1/EER results, calibrated false-accept performance, liveness, or the end-to-end **2.5-second target**.

The 30 November software record reports 40 backend tests, one frontend state-machine test and eight browser scenarios, in addition to actual station HTTP and restart/backup/restore checks. These are attributed to that recorded run, not counted as newly rerun tests on 1 December. The remote workflow was checked separately and both jobs were successful. CAD replay used Python 3.12.14, CadQuery 2.7.0 and NumPy 2.3.5; [the CAD verification record](../../hardware/pocket08-kit20-r2s/VERIFICATION.md) lists its exact scope.

## 3. Code, files and reproduction
The [source index](../../pi_demo/README.md) links the current station, model definitions, dependency instructions, tests and payment integration without duplicating the older demonstration. Its [manifest](../../pi_demo/source-manifest.json) pins the referenced source files.

The lightweight rechecks can be run from the FYP repository root without a camera, model files or external Python packages:

```sh
python code/evaluation/paired_outcomes.py --self-test
python code/experiments/coverage_policy.py
(
  cd gitea-um/palm_demo
  python -m unittest discover -s tests -p test_frame_scheduler.py -v
)
```

The second command is an invented-data accounting example, not an accuracy experiment. For the current station, follow the [dependency and manifest guide](../../../code/rasp/fpn-c-e10-shadow.md), then the [station run instructions](../../../code/rasp/fpn-c-e10-station.md). Trained weights and their independently trusted hashes must come from approved local storage. The repository alone does not restore historical trained-model performance.

## 4. Next checks
1. Check the physical Pi, fan, camera and light individually before closing the enclosure. Confirm stable simultaneous illumination and camera capture, without assuming the CAD proves power or thermal safety.
2. Assemble the selected R2S parts and record actual clearances, connector insertion, nut retention and cable/fan separation. Do not substitute an older print revision.
3. Validate the station on the actual Pi and camera: device format, focus, exposure, fresh-frame behaviour, enrollment/review/save and restart recovery. Keep participant material local and use only already-authorized samples.
4. Measure capture, ROI and matching time separately, then report end-to-end median/tail latency together with retries, rejections, wrong matches and failures. The 2.5-second target remains a target until measured.
5. Calibrate the acceptance threshold on a separate development set and check held-out users/conditions before making deployment claims.

This report is a dated progress record, not invented meeting minutes. Publishing the GitHub school-materials directory does not by itself constitute submission to the university's separate Gitea server.

