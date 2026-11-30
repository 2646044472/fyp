# Deliver the closed PalmPay pilot

The target is one shop or campus counter using simulated MOP funds. The PC owns customer enrollment and checkout. The phone owns balance, demo funding, and receipts. No live-money provider is configured. Real-camera acceptance remains a separate on-device check.

## Primary acceptance: actual capture-pipeline integration

The operator clarified that the capture pipeline is the priority. The Pi is currently unavailable and the operator selected local integration acceptance first. Run the real FPN station HTTP handlers and the real PalmPay service together on Linux, substituting only generated camera pixels and test models. Verify assigned identity and hand, preview, the capture-duration gate, selection, confirmation, save and automatic wallet binding, fresh-frame verification, settlement, and receipt recovery. Mock-provider payment alone does not satisfy this gate.

Explicitly test expired and cancelled capture sessions, leaving the counter during capture, a lost save response, station unavailability/restart, and duplicate payment retries. A local synthetic pass does not establish Pi camera quality or trained-model accuracy.

## Acceptance

- A new operator can start the app from documented commands and identify its operating mode.
- Counter registration, enrollment, purchase, phone receipt, refresh, retry, top-up, and sign-out work together.
- Financial activity includes funding as well as purchases, with clear receipts and recovery states.
- Cookie-authenticated writes reject cross-origin browser requests. Sign-in retries are bounded. Unsafe startup settings fail clearly.
- A reproducible health check, synthetic smoke test, ledger check, and backup verification support the pilot.
- Desktop, tablet, and phone layouts work with keyboard navigation, visible focus, loading, empty, offline, and error states.
- Automated checks and a fresh independent review support every completion claim.

## Delivery checkpoints

1. Ground the existing flows and compare backend, UX, and operating approaches. Produce a bounded design before code.
2. Build independent units: operator/customer experience, session and payment boundaries, and operations/recovery. Each unit has one owner and observable checks.
3. Run the integrated browser flows, failure paths, migration checks, and visual review. Fix findings and repeat the affected checks.
4. Record verified scope and remaining physical-device gates. Publish only under established user authorization.

## Throughput checkpoint

Three initial read-only investigations cover backend boundaries, user experience, and operations. Their artifacts are reports tied to source paths. Implementation will use disjoint file ownership after synthesis. The slow dependency is the shared API contract; resolve it before UI implementation. Keep the existing station protocol and dependency versions. Do not start Pi hardware or a public tunnel during software acceptance. Existing research changes and the graded school tree stay untouched.

## Progress

- Scope confirmed by the operator: single-shop/campus pilot, simulated funds, no merchant payment provider.
- Existing app baseline is commit c5517c1. Product acceptance is measured against the integrated application, not a mockup alone.

## Design synthesis

| Choice | Selected design | Rejected alternative and reason |
| --- | --- | --- |
| Customer experience | Palm pass with complete signed, date-grouped ledger activity | A new journal navigation would replace working routes before the pilot needs it. Keep its date grouping. |
| Counter experience | Preserve catalog and cart, improve enrollment steps, payment feedback, search, and failed edits | Additional dashboards, rewards, transfers, and merchant selection do not support the selected pilot. |
| Backend | Extend the existing atomic service with typed capabilities, ledger activity, and shared security boundaries | Splitting every domain into separate services would increase operating and regression costs. |
| Operations | One non-root app container, one SQLite volume, explicit configuration, readiness, and verified local backups | A native Windows service adds a second supported deployment lifecycle. Keep foreground scripts for development. |

The existing payment transaction remains the only settlement writer. Ledger activity is a projection of persisted records, not a client balance calculation. Funds are explicitly simulated even when recognition uses a real Pi. UI connection status comes from one shared connection state.

## Current file ownership

- Experience owner changes `apps/`, `packages/ui/`, `packages/design-tokens/`, and its new browser spec.
- Backend owner changes the API, shared capability and activity types, and security/activity behavior tests.
- Operations owner changes its new readiness module, database tools, container configuration, startup and test scripts, and CI.
- Coordinator changes delivery documents, verifies the integrated artifact, and reviews findings. Shared main-module integration belongs to the backend owner. Browser suites run sequentially against the shared test port.

## Throughput checkpoint after grounding

- Blocking first steps: confirmed pilot scope, inspected current ledger invariants, selected capabilities and activity API shapes before UI code.
- Independent workstreams: UI, backend boundaries, and operations have disjoint file ownership.
- Shared mutable state: one writer per source file. One integrated browser server at a time. No workers stage or publish Git changes.
- Smallest safe decomposition: three implementation owners plus coordinator verification. A broader rewrite and additional services are excluded.
