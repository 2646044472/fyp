# R2S verification record | 1 December 2026

## Inputs and scope

The reviewed inputs were the selected KIT20-R2S print ZIP, complete CAD/source ZIP, offline assembly HTML and separately delivered print-shop ZIP. Binary attachment upload is pending; this commit records their checksums and the completed verification. Their exact bytes are pinned in [SHA256SUMS](SHA256SUMS); renaming two files for repository links did not alter their contents.

The checks below ran in a development environment, not on a Raspberry Pi and not on fabricated hardware. Python was 3.12.14, CadQuery 2.7.0 and NumPy 2.3.5.

## Checks performed

| Check | Result | Limit |
| --- | --- | --- |
| Archive members | Paths reviewed before extraction; expected CAD, source, QA and instructions only | Not a guarantee about later modified downloads; verify hashes. |
| Source syntax | All eight archived Python files parsed successfully | Syntax does not prove design correctness. |
| Geometry replay | `python src/nutside.py` completed; generated lid is one valid CAD solid | Applies to the changed lid, not a complete regeneration of all carried-forward parts. |
| Selected lid equivalence | Regenerated `final/STL/02_lid_optics.stl` is byte-identical to the delivered STL | The regenerated STEP file was not claimed byte-identical. |
| Nut/access replay | `python src/qa.py` and `python src/more.py` completed; their two JSON outputs are byte-identical to the delivered files | Model assumptions and sampled positions, not physical fit. |
| Independent STL reader | All eight files have correct binary length, finite coordinates and exactly two incident faces per undirected edge after rounding coordinates to 0.0001 mm | Not a full self-intersection, orientation, slicer or printability proof. |
| Cross-package consistency | All eight STLs are byte-identical across the print, design and print-shop ZIPs | Confirms package agreement, not manufacturing quality. |
| Assembly illustrations | The two archived diagrams and all 14 embedded walkthrough stills were visually checked as CAD renders | Illustrations are not photos of a physical prototype. |

The walkthrough is self-contained; no external resource URLs or network-request calls were found. The reviewed publication inputs contain no palm photographs, model weights, participant-linked records, credentials or private machine paths. The archived human-facing instructions are original Chinese text; the repository companion guide is English.

## Replay outputs

The following three output files matched their delivered originals exactly:

```text
41fde0de90949669c2915ce8e19104e45f7387080255ef3a8922d88686bfc707  final/STL/02_lid_optics.stl
7ded349d2844a2fa10404e5ad3b584ffcd18960a1ff133dd5f2cc9cafe782c52  final/nutside_qa.json
6033ae89a8a41e7d80b5e796e9ce923103d40392139595895da9b424292090e4  final/access_qa.json
```

The nut model tests both sides with across-flats values 5.34/5.50/5.60 mm and thicknesses 2.15/2.40/2.55 mm. Sampled insertion translations show no modeled overlap; a 30-degree rotation produces modeled interference. Other tests cover the screw axis, screwdriver access, lamp, camera and connector envelopes. One PCB-clearance check explicitly restores the locating holes omitted from a rectangular board proxy; the proxy must not be mistaken for a measured complete camera board.

Commands and archive layout are in [README.md](README.md). No print, physical assembly, real-camera image-quality test, optical alignment measurement, powered thermal/electrical test or on-Pi inference timing was performed for this record.
