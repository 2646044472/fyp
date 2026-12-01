# Enclosure design development

This chronology records design decisions and delivered revisions. Earlier revisions are historical, not alternative print recommendations. Historical checks below are described only at the level supported by their recorded design notes; no old check total is reused as evidence for R2S.

| Period / revision | Problem or decision | Result and evidence boundary |
| --- | --- | --- |
| 27 November: Pocket 05 | Match the chosen OK65 USB ring light and OV5693 autofocus USB camera rather than an earlier assumed camera/lamp combination. | The layout aligned the camera optical axis and lamp opening. The camera support allowed for the nominal board envelope, while supplier-drawing dimensions were kept distinct from unmeasured physical dimensions. |
| 27 November: Pocket 06 | The user's fan and fixed-cable power adapter differed from assumed standard accessory shapes. | The enclosure and cable clearances were reconsidered using the actual component photographs. The installed fan was not treated as an official Active Cooler of known height. An increased-height option was considered pending a physical fit check. |
| 28 November: Pocket 08 A-P3 OPEN | Make the enclosure smaller and simpler without a large wraparound cable cover. | The selected open-tail layout accepted exposed external cables, retained the Pi protection and lamp collar, and supplied fit gauges. Its recorded digital movement and slicing checks were for that revision, not proof of a printed assembly or the later R2S package. |
| Subsequent P3 R1 | Revise the shared lamp/tower mount and its fasteners. | The delivery record identifies a changed collar and updated assembly package. This is superseded; its collar and fastener instructions must not be mixed with KIT20. |
| 30 November: KIT20 and R2 | Standardize the hardware around six M3×8 screw/nut pairs, then address difficult first-turn nut support. | R2 introduced the outside corner-nut starter and camera assembly aids. The intermediate print recommendation was held while the nut-starting sequence was being corrected. |
| 30 November: selected KIT20-R2S | Remove the bulky temporary camera support jig and nut-pushing pin while preserving the camera cradle and screw axes. | The optical lid received side-fed nut slots. The large temporary part 08 and pin 10 were removed; the eight-part set is 01–07 plus the corner starter 09. Delivered notes identify part 02 as the only changed STL/STEP from R2. This historical comparison was not independently regenerated from the older R2 archive in the present recheck. |
| 1 December: source and delivery verification | Make the selected design reproducible and distinguish model checks from physical acceptance. | The included source regenerated the selected lid STL byte-for-byte. Both nut-travel and access QA JSON outputs matched the delivered files. An independent reader checked all eight STL structures and edge counts. The same eight STLs were byte-identical across the delivered print, design and print-shop packages. |

## What the R2S checks mean

The model checks use specified nut envelopes and sampled insertion positions. They support the designed assembly motion within those assumptions. The asymmetric slot preserves the screw axes and permits horizontal nut entry; modeled interference when a nut turns by 30 degrees supports resistance to continuous nut spinning. None of this measures printed friction, plastic compliance, material shrinkage, fastener quality or the tolerances of a supplied camera board.

The next milestone is therefore a controlled physical fit and powered-device check, followed by real-camera operation. A render, a closed digital solid and a passing clearance calculation do not establish that milestone.

[Current package and English assembly summary](README.md) · [Detailed verification](VERIFICATION.md)
