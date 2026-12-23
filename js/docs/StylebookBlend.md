# Stylebook Blend

Mixes two styles into one description.

**Quick start:** connect one Style node to `style_chain` and another to `style_b`, both from their third output, `style_chain`. Then set `ratio`.

## Inputs

| Input | What it does |
|---|---|
| `style_chain` | The first style, A. |
| `style_b` | The second style, B. With nothing connected, A passes through unchanged. |
| `ratio` | 0.0 is all A, 1.0 is all B. |

## Outputs

- `prompt`: the finished text with the blended style.
- `negative`: the negative text for the blend.
- `style_chain`: connect to Stylebook Artist or Modifier.

## Tips

- This blends the two written descriptions, not two images. The style that comes first in the text has the most effect, so the biggest change is around 0.5.
- Type your subject in the Style node connected to `style_chain`.
