# Stylebook Sheet

Renders one subject in many styles in a single run.

**Quick start:** type a subject, click **Choose styles** and pick as many as you like, then wire `prompt` into a CLIP Text Encode node. Every style becomes its own image.

## Inputs

| Input | What it does |
|---|---|
| `style_chain` | Optional. Artists and modifiers on it apply to every style. A style on it is replaced. |
| `user_prompt` | The one subject every style renders. |
| `styles` | The styles to render, one per line or separated by commas. While this has anything in it, `count`, `category` and `tag_filter` are ignored. |
| `count` | How many styles to draw when `styles` is empty. |
| `category` | Limits the draw to one category. |
| `tag_filter` | Limits the draw further. Separate terms with commas; every term must match. |
| `seed` | Same seed and filters, same set of styles. |

## Outputs

All three are lists in the same order, one entry per style.

- `prompt`: the finished text for each style.
- `negative`: the negative text for each style.
- `style_names`: which style made which image.

## Tips

- To keep a drawn set, right-click and choose **Pin this pick**. It writes the names into `styles`.
- A name that matches nothing is skipped, and the node says so.
