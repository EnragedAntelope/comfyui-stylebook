# Stylebook Modifier

Adjusts one thing about the picture: its lighting, colour, era, period clothing, finish or mood. Place it last in the chain.

**Quick start:** connect `style_chain`, choose an `axis`, and click **Open modifier gallery** to pick from the pictures. A new node is set to **Off** and changes nothing.

## Inputs

| Input | What it does |
|---|---|
| `style_chain` | The chain from any other Stylebook node. |
| `axis` | What to adjust. Each axis holds one modifier, so use one node per axis. |
| `mode` | **Pick** one modifier yourself, **Random** by seed, or **Cycle** through the axis one run at a time. |
| `modifier` | The modifier to use in Pick mode. The list follows `axis`. |
| `seed` | Same seed and axis, same modifier. |
| `cycle_index` | Position in the list for Cycle mode. It advances by itself with each queued run. |

## Outputs

- `prompt`: the finished text so far, including this modifier.
- `negative`: the negative text from the chain.
- `style_chain`: connect to another Modifier node, or to Blend or Sheet.

## Tips

- `era` changes how the picture is rendered and adds nothing to it. `period_dress` adds period clothing. Use both for a full period look.
- Some styles already fix an axis: a cyanotype is always blue. A modifier on that axis is dropped, and the node says so.
