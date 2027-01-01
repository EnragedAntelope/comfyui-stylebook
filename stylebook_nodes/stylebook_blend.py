"""StylebookBlend node - blend two styles at a ratio.

Wire a second style chain into ``style_b`` to blend it with the current
chain's style. ``ratio`` runs 0.0 (pure A) to 1.0 (pure B).
"""

from __future__ import annotations

try:
    from . import schema_options as opt
    from .node_support import readout_text, report, resolved_ui
    from .stylebook_core import (
        ARTIST_MAX, _split_items, dump_chain, filter_modifiers, get_blocked_axes,
        parse_chain, readout_detail, render_negative, render_prompt,
        resolve_meta, resolved_summary, subtle_prose,
    )
except ImportError:  # pragma: no cover - standalone/test context
    from stylebook_nodes import schema_options as opt
    from stylebook_nodes.node_support import readout_text, report, resolved_ui
    from stylebook_nodes.stylebook_core import (
        ARTIST_MAX, _split_items, dump_chain, filter_modifiers, get_blocked_axes,
        parse_chain, readout_detail, render_negative, render_prompt,
        resolve_meta, resolved_summary, subtle_prose,
    )

try:
    from comfy_api.latest import io  # type: ignore[import-not-found]
    _COMFY_AVAILABLE: bool = True
except ImportError:  # pragma: no cover
    _COMFY_AVAILABLE = False


#: Blend splits tag strings exactly as the renderer does. This was a
#: second copy of the same three lines; two implementations of "split a
#: tag string" is one more than the pack should have.
_items = _split_items


def _take(items: list[str], share: float) -> list[str]:
    """Take a leading share of *items*, always keeping at least one.

    Tag strings are written defining-term-first, so the leading slice is
    the part that carries the style.
    """
    if not items:
        return []
    count = max(1, round(len(items) * share))
    return items[:min(count, len(items))]


def _join_proses(lead_prose: str, follow: str, follow_prose: str) -> str:
    """One sentence that leads with one style and carries the other."""
    return (
        f"{lead_prose.rstrip('.')}, carrying the character of {follow}: "
        f"{follow_prose.rstrip('.')}."
    ).strip()


def blend_styles(style_a: dict, style_b: dict, ratio: float) -> dict:
    """Return a synthetic style record interpolating *style_a* and *style_b*.

    The ratio genuinely changes the output at every value, rather than
    only at the endpoints:

    * it sets how many tag items each side contributes, so 0.25 gives a
      mostly-A tag list and 0.75 a mostly-B one;
    * it decides which style leads the prose sentence, because whichever
      style is named first dominates how a prose model reads the result.
    """
    # NaN survives min/max untouched -- every comparison against it is
    # False -- and then round(NaN) raises ValueError deep inside _take.
    # The widget's own min/max keeps this off the normal path; a chain
    # carrying a hand-written value does not.
    if ratio != ratio:
        ratio = 0.5
    ratio = min(1.0, max(0.0, float(ratio)))
    a_label = style_a.get("label", "A")
    b_label = style_b.get("label", "B")

    a_items = _take(_items(style_a.get("tags", "")), 1.0 - ratio)
    b_items = _take(_items(style_b.get("tags", "")), ratio)

    if ratio >= 0.5:
        lead_rec, follow_rec = style_b, style_a
        lead, follow = b_label, a_label
        tag_items = b_items + a_items
    else:
        lead_rec, follow_rec = style_a, style_b
        lead, follow = a_label, b_label
        tag_items = a_items + b_items

    seen: set[str] = set()
    merged_tags: list[str] = []
    for item in tag_items:
        if item.lower() not in seen:
            seen.add(item.lower())
            merged_tags.append(item)

    blended = dict(style_a)
    # "strong" reads these, and they belong to whichever style leads.
    for field in ("emphasis", "strength_tail"):
        blended[field] = lead_rec.get(field, "")
    blended["id"] = f"blend_{style_a.get('id', 'a')}_{style_b.get('id', 'b')}"
    blended["label"] = f"{a_label} x {b_label}"
    blended["tags"] = ", ".join(merged_tags)
    blended["prose"] = _join_proses(
        lead_rec.get("prose", ""), follow, follow_rec.get("prose", "")
    )
    blended["prose_subtle"] = _join_proses(
        subtle_prose(lead_rec), follow, subtle_prose(follow_rec)
    )
    blended["negative"] = ", ".join(
        _items(style_a.get("negative", "")) + _items(style_b.get("negative", ""))
    )
    blended["blocks"] = sorted(
        set(style_a.get("blocks", [])) & set(style_b.get("blocks", []))
    )
    blended["blend"] = {
        "a": style_a.get("id"),
        "b": style_b.get("id"),
        "ratio": round(ratio, 3),
        "lead": lead,
    }
    return blended


def build_blend_chain(
    chain_json_a: str,
    chain_json_b: str,
    ratio: float,
) -> tuple[dict, list[str]]:
    """Blend two chains and return ``(chain, warnings)``."""
    chain_a = parse_chain(chain_json_a)
    chain_b = parse_chain(chain_json_b)
    style_a = chain_a.get("style")
    style_b = chain_b.get("style")
    warnings: list[str] = []

    if style_a is None and style_b is None:
        warnings.append("Blend: neither input carries a style. Passing through.")
    elif style_b is None:
        warnings.append(
            "Blend: style B carries no style, so there is nothing to "
            "blend with. Passing style A through."
        )
    elif style_a is None:
        warnings.append("Blend: no style on the A input. Using style B alone.")
        chain_a["style"] = style_b
    elif ratio <= 0.001:
        chain_a["style"] = style_a
    elif ratio >= 0.999:
        chain_a["style"] = style_b
    else:
        chain_a["style"] = blend_styles(style_a, style_b, ratio)

    # So would B's subject, format and strength when A does not set them,
    # which is every case where only B is wired. A still wins where both do.
    chain_a["_meta"] = {**chain_b["_meta"], **chain_a["_meta"]}

    # Artists and modifiers from the B branch would otherwise be lost, and
    # that holds when one side has no style too: an Artist-only chain wired
    # into B used to vanish behind a pass-through.
    # ARTIST_MAX holds across a blend too; A's artists keep their places.
    artists = chain_a.setdefault("artists", [])
    over_cap: list[str] = []
    for artist in chain_b.get("artists", []):
        if artist in artists:
            continue
        if len(artists) >= ARTIST_MAX:
            over_cap.append(artist.get("label", "?"))
            continue
        artists.append(artist)
    if over_cap:
        warnings.append(
            f"Blend: the chain holds the maximum of {ARTIST_MAX} artists, so "
            f"B's {', '.join(repr(label) for label in over_cap)} were dropped."
        )

    # One modifier per axis still holds across a blend, and the A branch
    # is the primary chain, so an axis A already occupies stays with A.
    merged = chain_a.setdefault("modifiers", [])
    occupied = {mod.get("axis") for mod in merged}
    for mod in chain_b.get("modifiers", []):
        axis = mod.get("axis")
        if axis in occupied:
            warnings.append(
                f"Blend: both branches set the {axis} axis. Keeping A's "
                f"modifier and dropping B's '{mod.get('label', '?')}'."
            )
            continue
        occupied.add(axis)
        merged.append(mod)

    # The style may have changed (B's, or a blend that blocks the axes both
    # sides block), so a modifier A carried can now sit on a fixed axis.
    # Style does this for its own chain; a blend has to as well.
    chain_a["modifiers"], dropped = filter_modifiers(
        merged, get_blocked_axes(chain_a["style"])
    )
    for mod in dropped:
        warnings.append(
            f"Blend: '{chain_a['style'].get('label', '?')}' already fixes the "
            f"{mod.get('axis', '?')} axis, so the '{mod.get('label', '?')}' "
            f"modifier was dropped."
        )

    return chain_a, warnings


if _COMFY_AVAILABLE:

    class StylebookBlend(io.ComfyNode):
        """Blend two styles at a controllable ratio."""

        @classmethod
        def define_schema(cls) -> io.Schema:
            return io.Schema(
                node_id="StylebookBlend",
                display_name="Stylebook Blend",
                category="conditioning/stylebook",
                description=(
                    "Blend two styles into one description. Feed one Style "
                    "node's style_chain into style_chain and another into "
                    "style B, then set the ratio: 0.0 is pure A, 1.0 is pure "
                    "B. This is a blend of the two written descriptions, not "
                    "of two images: the ratio sets how much of each style's "
                    "keyword list survives and which of the two leads the "
                    "sentence. Leading is what decides the result, so the "
                    "biggest change happens as the ratio crosses 0.5."
                ),
                inputs=[
                    io.Custom(opt.CHAIN_TYPE).Input(
                        "style_chain",
                        display_name="style_chain",
                        optional=True,
                        tooltip="The primary style chain, style A.",
                    ),
                    io.Custom(opt.CHAIN_TYPE).Input(
                        "style_b",
                        display_name="style B",
                        optional=True,
                        tooltip=(
                            "The second style chain. Connect another Style "
                            "node's style_chain output here, which is its "
                            "third output, not prompt. Without it there is "
                            "nothing to blend and A passes through."
                        ),
                    ),
                    io.Float.Input(
                        "ratio",
                        default=0.5,
                        min=0.0,
                        max=1.0,
                        step=0.05,
                        round=0.01,
                        display_mode=io.NumberDisplay.slider,
                        tooltip=(
                            "0.0 is pure style A, 1.0 is pure style B. In "
                            "between, the ratio sets how much of each "
                            "style's description survives, and which of the "
                            "two leads the result."
                        ),
                    ),
                ],
                outputs=[
                    io.String.Output(display_name="prompt"),
                    io.String.Output(display_name="negative"),
                    io.Custom(opt.CHAIN_TYPE).Output(display_name="style_chain"),
                ],
                has_intermediate_output=True,
            )

        @classmethod
        def execute(
            cls,
            style_chain: str = "",
            style_b: str = "",
            ratio: float = 0.5,
        ) -> io.NodeOutput:
            chain, warnings = build_blend_chain(style_chain, style_b, ratio)
            report(warnings)

            meta = resolve_meta(chain)
            subject = chain["_meta"].get("user_prompt", "")
            prompt = render_prompt(chain, meta, subject)
            # No style/artist/modifier/axis: a blend's style is a synthetic
            # merged record, not a single named pick a Pin menu item could
            # write back to a widget (Blend has no Pin item -- see
            # js/stylebook_readout.js). Copy resolved prompt still works
            # off `prompt` alone.
            ui = resolved_ui(
                prompt,
                readout=readout_text(
                    resolved_summary(chain),
                    readout_detail(chain, meta, subject),
                    warnings,
                ),
            )
            return io.NodeOutput(prompt, render_negative(chain), dump_chain(chain), ui=ui)
