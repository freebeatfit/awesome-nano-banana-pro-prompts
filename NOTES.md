# Sources & Sync Notes

The initial collection uses the saved December 8 verification data and creator previews from [Awesome Nano Banana 3 Prompts](https://github.com/freebeatfit/awesome-nano-banana-3-prompts). The source records supply the prompt text, attribution, preview, model, and aspect ratio.

## Initial import

| Model recorded by the source | Text to image | Image edit | Total |
| --- | ---: | ---: | ---: |
| Nano Banana Pro | 90 | 16 | 106 |
| Nano Banana 2 | 62 | 12 | 74 |
| Total | 152 | 28 | 180 |

The 180 prompts come from 79 creators. Five entries retain an unset aspect ratio from the source. The import leaves out 131 Nano Banana 2.1 and 22 Nano Banana entries.

Seven entries labeled Nano Banana 2 in the source were also excluded after reading the saved original-post evidence.

| Original post | Reason |
| --- | --- |
| [@Samann_ai](https://x.com/Samann_ai/status/1992171138730885618) | The caption names Pro in styled lettering. |
| [@dotey](https://x.com/dotey/status/1995944319677554985) | The caption names Pro with a spelling variation. |
| [@munou_ac](https://x.com/munou_ac/status/1996129537806213597) | The Japanese caption names Pro. |
| [@YaseenK7212](https://x.com/YaseenK7212/status/1996559154240967144) | The caption says “Gemini Nano Banana 3.0”. |
| [@Salmaaboukarr](https://x.com/Salmaaboukarr/status/1998394870759567373) | Three models are mentioned without identifying which produced the selected image. |
| [@CharaspowerAI](https://x.com/CharaspowerAI/status/1998432458941858282) | The caption names Banana Pro. |
| [@daaaaanc](https://x.com/daaaaanc/status/2027203679804428507) | The caption compares Pro and 2 without assigning the images to either model. |

## Daily sync

[scripts/sync.py](scripts/sync.py) reads the public feeds credited in the README and searches for Nano Banana Pro and Nano Banana 2 posts. It uses the optional `X_BEARER_TOKEN` for X Search. Candidate posts are checked against FxTwitter for the creator, prompt and attached image. Daily additions require a single in-scope model named in the verified post or creator reply. Existing published entries and previews stay in place on subsequent runs.

[site/nano-banana-pro-prompts.json](site/nano-banana-pro-prompts.json) records the selections for the Freebeat page. The 12 matching JPEGs are in [site/gallery](site/gallery).
