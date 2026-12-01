# Pocket 08 KIT20-R2S: enclosure design and assembly package

**Selected revision:** KIT20-R2S, delivered on 30 November 2026 and checked again on 1 December. This supersedes KIT20, KIT20-R2 and earlier Pocket print packages. Do not mix their optical lids or assembly instructions.

The design targets a Raspberry Pi 5 with its installed fan, an OV5693 USB autofocus camera board and an OK65 ring light. These names identify the intended components, not a measured acceptance of a particular delivered unit. The light should be independently powered for initial testing. Camera dimensions, fan height, plug envelopes and lamp-clamp reach require checks against the actual hardware.

## Files included

| File | Size | Contents and use |
| --- | ---: | --- |
| Print geometry ZIP (attachment pending) | 680,377 bytes | Eight selected STL files: 01–07 and 09, one of each. |
| CAD/source/check ZIP (attachment pending) | 1,953,232 bytes | Eight Python source files, eight final STEP solids, the same eight STLs, two reference STEP inputs, three digital-QA JSON files, assembly diagrams and original instructions. |
| Offline assembly walkthrough (attachment pending) | 1,774,225 bytes | Self-contained interactive assembly model and 14 CAD stills. Open the separately delivered file locally; this commit does not include the HTML. |
| [Artifact checksums](SHA256SUMS) | — | SHA-256 checksums for the three exact delivered artifacts. |
| [Independent mesh recheck](mesh-recheck-2026-12-01.json) | — | Per-part hashes, triangle counts, bounding boxes and rounded-edge checks. |
| [Verification and replay](VERIFICATION.md) | — | What was rerun, commands, results and limitations. |
| [Design development record](CHANGELOG.md) | — | Why the design moved from the earlier Pocket layout to the selected R2S package. |

The design ZIP and HTML have ASCII filenames here for easier linking; their contents are unchanged from the delivered originals. The original archived instructions and walkthrough captions are in Chinese. This page supplies the English assembly and reproduction summary. The source ZIP contains no trained weights, participant images, credentials or captured runtime records. Its two reference STEP files are rebuild inputs, **not alternative current print parts**. The separate print-shop ZIP is not duplicated: its eight STLs were checked as identical to the two included ZIPs.

### Printable bill of parts

| File | Purpose | Quantity |
| --- | --- | ---: |
| `01_base.stl` | Main enclosure base | 1 |
| `02_lid_optics.stl` | R2S optical lid with side-fed camera-nut channels | 1 |
| `03_camera_cradle.stl` | Retained camera back support | 1 |
| `04_cable_gate.stl` | Removable cable gate | 1 |
| `05_A_typeC.stl` | Type-C-side locating shoe | 1 |
| `06_B_opposite.stl` | Opposite locating shoe | 1 |
| `07_C_USB.stl` | USB-side locating shoe | 1 |
| `09_shell_starter.stl` | Temporary nut-starting tool for the four enclosure corners | 1 |

Parts 08 and 10 were removed in R2S; their absence is intentional. Part 03 was **not** removed. The hardware plan remains six headed M3×8 machine screws and six M3 nuts, plus the lamp's original hand-tightened clamps. The design does not call for extra flat or spring washers.

## Printing and assembly summary

The delivered starting specification is millimetres, PETG, supplied flat orientation, 0.20 mm layers, a 0.4 mm nozzle and four walls, without scaling. Do not generate internal support in the two nut channels of part 02. These are proposed print settings, not a certified process or a physical print result. Check the actual slicer preview, bridges and access to remove support before manufacturing.

1. Check the unpacked Pi/fan, camera and lamp against the CAD. Confirm that neither wiring nor connectors must be forced. Test the components separately before enclosure assembly.
2. On a clean, non-shedding soft surface, turn the **empty** optical lid over with its lens side facing the table. The camera's lens also faces the table; align its connector with the opening, seat the board gently and place the retained part 03 over its back.
3. Fit one camera nut at a time. Lay it flat and slide it horizontally from the outside channel to the inner stop. Keep the lid horizontal; before the screw engages, a nut can still slide out through the entry channel. A small screwdriver tip may gently finish the slide, but must not lever against the plastic.
4. Start the M3×8 screw from the back. If it binds, back out and realign the nut instead of forcing it. Stop when the support is seated; repeat on the other side. The screw positions must not press on the camera board.
5. Fit the Pi locating pieces and route cables away from the fan. Fit the cable gate and lid. Use part 09 to start the four enclosure-corner nuts, then remove the tool. Fit the ring light last using its original clamps.
6. Check that the actual nuts slide freely and that threads start without force. The delivered print note asks for approximately 5.7–5.9 mm channel width and at least 2.85 mm clear height. Nominal CAD dimensions alone do not guarantee those printed dimensions.

The walkthrough visualizes this sequence; it is not evidence of a completed physical assembly. Stop if the supplied component dimensions, printed slots or screw reach differ from the model. Camera focus, image corners, illumination uniformity, cable strain, fan airflow and powered temperatures remain acceptance checks.

## Rebuild the selected lid

Extract the design/source ZIP into a disposable working directory. Use Python 3 with CadQuery 2.7 and NumPy, then run from the extracted archive root:

```sh
python src/nutside.py
python src/qa.py
python src/more.py
```

These commands rebuild the changed R2S lid and repeat the nut-travel and access checks. The other seven final parts are carried-forward CAD/STL assets in the archive, not seven newly regenerated parts from this command. `reference/` must remain alongside `src/` and `final/`. Work on a copy because the scripts overwrite generated files under `final/`.

The archived `src/package.py` is the original packaging recipe. It checks eight meshes and writes the original Chinese-named ZIPs, and consequently expects the original text files in the extracted archive. Packaging was not rerun for this progress note. See [VERIFICATION.md](VERIFICATION.md) for the independent checks that were actually run.

[Progress note](../../minutes_note/progess%20notes/2026-12-01-pi-demo-and-cad.md)
