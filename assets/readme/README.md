# README visuals

| File | Used by | Content |
| --- | --- | --- |
| `overview.png` | `README.md`, `README_ZH.md` | The DeepCode framework, with what DeepCode adds highlighted: verified completion, staying on track, persistent Goals, and self-evolution (planned) |
| `goal-loop.png` | `docs/guide/goals-and-headless.md`, `docs/guide/zh.md` | How a Goal reaches complete: the checklist, Turns of work, the stops and the completion check |
| `deepcode-2.5.jpg` | `README.md`, `README_ZH.md` | The [DeepCode 2.5 release film](https://youtu.be/TQ77G5EGuGs) on YouTube (1:34) |
| `deepcode-demo.jpg`, `deepcode-demo.zh.jpg` | Website video pages | The Hals castle drone shot beside the reconstructed point cloud |
| `web-ui.png`, `web-ui.zh.png` | README Goal example and website | The Web client after a real Goal, with the Goal card open on its completion check |
| `settings-models.png`, `settings-models.zh.png` | `docs/guide/models.md`, `docs/guide/zh.md` | Settings → Models: model connections and the agent model |
| `stargazer-orgs.png` | `README.md`, `README_ZH.md` | Companies, universities and research institutes that people who starred DeepCode list on their GitHub profiles |
| `framework2.png` | `docs/paper2code.md` | The Paper2Code architecture: blueprint generation, iterative coding, verification and repair |

The release film cover uses a relative Markdown image path for local previews.
`setup.py` converts that path to a raw GitHub URL for PyPI. Other shared
figures already use raw GitHub URLs. Those URLs work once the files reach `main`.

## Diagrams

`overview` and `goal-loop` are abstract framework figures in the style of
`framework2.png`, drawn as SVG by `src/overview.py` and `src/goal.py` with the
shared kit in `src/kit.py`. Both languages use the same English diagrams.

```bash
python3 assets/readme/src/overview.py overview.html
python3 assets/readme/src/goal.py goal-loop.html
```

Screenshot each page with a device scale factor of 2: `overview` at 1400×608
and `goal-loop` at 1400×442, for example with Playwright's `page.screenshot`.
Keep them abstract: block names, arrows and the key formulas, not
configuration details. In `overview`, highlight only what DeepCode adds and
mark anything not shipped yet as planned. Change them when the structure they show changes.

## Stargazer organizations

`stargazer-orgs.png` shows organizations taken from the public "company" field
of the GitHub profiles of people who starred DeepCode. Affiliations are
self-reported. Names were merged and checked by hand. Every organization shown
appears in that data, and the "2,000+ more" stays below the reviewed count. The
counts and the script that draws the card are kept outside the repository.
Replace the image when the numbers are refreshed.

## Product demo

The [English film](../../website/public/media/deepcode.mp4) and
[Chinese film](../../website/public/media/deepcode.zh.mp4) use
[Castle ruins in Germany](https://commons.wikimedia.org/wiki/File:Castle_ruins_in_Germany.webm)
by Ingo Zahlheimer, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).
The source was trimmed, muted, transcoded, reconstructed in 3D and edited
with overlays and original music. The covers show the source and the
reconstruction side by side.

The development footage comes from a DeepCode 2.5.0 session using
Qwen4-Max via DashScope. The session produced the reconstruction scripts,
the WebGL viewer and camera poses. It reached its token budget before
dense reconstruction completed. The published project includes follow-up
work on rectification, filtering, presentation, mobile controls and playback.
The 3D scene only covers the surfaces observed by the camera.

The [project archive](../../website/public/media/Video-to-3D.zip) includes
the pipeline, attribution, reproduction steps, data and viewer.
Keep [chapter positions](../../website/src/components/Watch.astro), captions
and the covers in sync with both one-minute edits.

## Screenshots

Capture real product states with an isolated `DEEPCODE_HOME`, a throwaway
project and no API keys, personal paths, account identifiers, environment
variables of your own (start the service without them) or private conversation
content on screen. Keep each image under 2 MB, use the light theme, and do not
use decorative mockups.

`web-ui` and `settings-models` were taken on 2026-11-02 at 1440×900 with a
device scale factor of 1.5, in English and in Chinese (the interface language
is stored under `deepcode.desktop.locale.v1` in local storage). A real model
(Volcengine Ark `glm-5.3-flash`) worked a Goal on a small inventory project
with two planted bugs: it proposed a checklist, the checklist was confirmed,
and with `goal.completionVerifier` set to `reviewer` the Goal completed after
DeepCode ran the checks and the independent review proved each requirement.
The default access was then set to Ask and the Goal card opened on its
completion check.

`framework2.png` is the README-compatible rendering of
`../framework2.pdf`. Keep the PDF as the source-quality original.
