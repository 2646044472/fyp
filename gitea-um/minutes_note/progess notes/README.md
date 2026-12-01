# Palm recognition: progress notes

Start with the **research report** for the decisions and their rationale. Use the tables to check a particular result or the timeline to see how the prototype developed.

| Read | What you will find |
| --- | --- |
| [Pi demo and enclosure CAD · 1 December 2026](2026-12-01-pi-demo-and-cad.md) | Current FPN + C E10 demo, verified software integration, Pocket 08 KIT20-R2S design and remaining on-device checks. |
| [Research report · 18 November 2026](2026-11-18.md) | What changed when we varied the palm crop, recognizer and training procedure; which failures remained. |
| [Experimental results · 18 November 2026](2026-11-18-experimental-results.md) | Seventeen tables with probe counts, comparable galleries, rejection results and protocol limits. |
| [Follow-up comparisons · 18 November 2026](2026-11-18-follow-up-comparisons.md) | Five later checks: the same 252 MPD probes, X-Palm gallery mismatch, crop-boundary repair, white-background examples and seed-specific training overlap. |
| [Crop routing and training · 18 November 2026](2026-11-18-crop-routing-and-training.md) | Does augmentation transfer? When does a fallback crop identify the right hand, and how often does the system actually accept it? |
| [Development timeline · September–November 2026](2026-09-to-11-development.md) | From camera acquisition and alignment to enrollment recovery and dataset screening. |

The [attachments folder](attachments/) holds the two illustrations used in the report: a pipeline diagram and the outcomes for the same 94 queries before and after mask repair. Both are schematics or aggregate results, not participant images.

[Research code and synthetic walkthrough](../../research_code/README.md) · [School project and meeting notes](../../README.md)

