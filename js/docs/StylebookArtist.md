# Stylebook Artist

Adds one artist's influence to the chain. Place it after Stylebook Style, and add more Artist nodes to combine several.

**Quick start:** connect `style_chain` from the Style node, click **Open artist reference**, and search by name, by movement, or by what the work looks like.

## Inputs

| Input | What it does |
|---|---|
| `style_chain` | The chain from Stylebook Style or another Artist node. |
| `mode` | **Pick** one artist yourself, **Random** by seed, or **Cycle** through the list one run at a time. |
| `artist` | The artist to use in Pick mode. |
| `category` | Limits Random and Cycle to one category. |
| `tag_filter` | Limits Random and Cycle further. Separate terms with commas; every term must match, so `ink, japanese` finds artists who are both. |
| `seed` | Same seed and filters, same artist. |
| `cycle_index` | Position in the list for Cycle mode. It advances by itself with each queued run. |
| `artist_detail` | How every artist in the chain is written: name, description, or both. |

## Outputs

- `prompt`: the finished text so far, including this artist.
- `negative`: the negative text from the chain.
- `style_chain`: connect to another Artist node, or to Modifier, Blend or Sheet.

## Tips

- If your model does not know the name, set `artist_detail` to **Descriptor only**. The written description does the work.
- Two or three artists blend better than five. **Names + lead descriptor** keeps them distinct.
- An artist already in the chain is skipped, and the node says so.
