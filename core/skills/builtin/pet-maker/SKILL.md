---
name: pet-maker
description: Draw a companion (pet) for DeepCode from a few words, or change one the user already has. Use when the user asks for a custom pet, mascot, or companion that lives on the DeepCode page.
license: MIT
---

# Pet Maker

Draw one small animated character as a single SVG file and add it to DeepCode. It lives on the
page at 48 to 150 pixels and acts out how the user's Sessions are doing.

## Steps

1. Take the character from what the user said. Decide what they left open (colours, one memorable
   feature, a short name) instead of asking.
2. Read `references/template.svg`. It is a complete, working pet: keep its structure, draw a new
   character. Never hand the template back with other colours.
3. Write the drawing to a new file in a temporary folder, not in the user's project.
4. Add it with the script in this Skill's folder:

   ```bash
   python3 <skill folder>/scripts/add_pet.py /tmp/<folder>/pet.svg --name "Mochi" --description "A sleepy red panda"
   ```

   It checks the file and prints what to fix. To redraw a pet that exists, add `--replace <id>`
   with the id it printed.
5. Tell the user its name and that it is now under Settings, Companion.

## The drawing

- `viewBox="0 0 120 110"`, transparent background, facing right, filling most of the box with a
  few pixels of room for movement.
- Bold, simple shapes and one clear silhouette: it is mostly seen at 90 pixels. Large eyes, thick
  strokes, no fine detail, no text. It must read on a white page and on a dark one, so
  give dark limbs a lighter outline.
- Group what moves separately (body, limbs, tail) and set `transform-origin` in the drawing's own
  units.
- Later shapes cover earlier ones: tail and far limbs, body, near limbs, what is worn on the body,
  head, face. A scarf goes around the neck, over the body and under the head, with its ends hanging
  in front.
- Only shapes, gradients and a `<style>`. No scripts, event handlers, links, fonts, embedded or
  remote images, `foreignObject` or `<!ENTITY>`. It is shown as an image, so these do nothing.
- Animate with CSS keyframes on `transform` and `opacity`. DeepCode stops all of them for people
  who prefer reduced motion, so each state must also be recognisable from its still pose.

## The states

DeepCode sets `data-state` on the root `<svg>`. Show a pose for each one: change the face as well as
the movement, by showing and hiding groups. Draw eyes and mouth in a colour that stands out from what
is right behind them: light ones on dark eye patches or a dark face.

| `data-state` | When | Show |
| --- | --- | --- |
| `idle` | nothing is happening | calm breathing |
| `working` | a Session is at work | busy, quick movement |
| `waiting` | a Session needs the user | trying to be noticed, something amber |
| `done` | a Session has finished | pleased, something green |
| `failed` | a Session stopped on an error | dizzy or sad, something red |
| `asleep` | nobody has been here for a while | closed eyes, slow breathing |
| `happy` | it is being stroked | delighted |
| `held` | it is being carried | surprised, dangling |

Write rules as `svg[data-state="working"] .body { … }`. The root needs `data-state="idle"` in the
file so that it also looks right on its own.
