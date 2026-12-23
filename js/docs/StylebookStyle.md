# Stylebook Style

Writes your subject into a visual style. Start every chain with this node.

**Quick start:** type a subject in `user_prompt`, click **Open style gallery**, pick a picture, and wire `prompt` into a CLIP Text Encode node.

## Inputs

| Input | What it does |
|---|---|
| `style_chain` | Optional. Builds on another Stylebook node. |
| `user_prompt` | Your subject. Type it here or connect any text output. |
| `mode` | **Pick** one style yourself, **Random** by seed, or **Cycle** through the list one run at a time. |
| `style` | The style to use in Pick mode. |
| `category` | Limits Random and Cycle to one category. |
| `tag_filter` | Limits Random and Cycle further. Separate terms with commas; every term must match, so `ink, flat` finds styles that are both. |
| `seed` | Same seed and filters, same style. |
| `cycle_index` | Position in the list for Cycle mode. It advances by itself with each queued run. |
| `format` | `prose` writes a sentence, `tags` writes a keyword list. Use whichever your model prefers. |
| `strength` | `subtle` keeps only the defining phrase, `strong` pushes the style harder. |
| `placement` | `append` puts your subject first, best with prose. `prepend` puts the style first, best with tags. |

## Outputs

- `prompt`: the finished text.
- `negative`: what the style is not. Wire it into your negative encoder if you run above CFG 1.
- `style_chain`: connect to Stylebook Artist, Modifier, Blend or Sheet.

## Tips

- After a run, the node shows what it picked. Right-click it for **Copy resolved prompt** and **Pin this pick**, which keeps a Random result you like.
- To sweep a category, use Cycle and raise Batch count: `cycle_index` reads **(auto)** while it moves on its own. To hold one position, right-click and turn off **Auto-advance cycle**.
- In the gallery, a **scene** badge means the style also decides the setting, and an **adds** badge means it brings an object with it. `strength` set to `subtle` reduces both.
