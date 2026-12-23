"""Shared helpers for the node classes.

Kept apart from ``stylebook_core`` so the engine stays free of any
ComfyUI import and remains testable on a runner without ComfyUI.
"""

from __future__ import annotations

import json

#: Longest readout shown on the node face. Past this the text stops being
#: glanceable and the node grows enough to shove the graph around.
READOUT_LIMIT = 300


def report(warnings: list[str]) -> None:
    """Print engine warnings to the ComfyUI console."""
    for warning in warnings:
        print(f"[Stylebook] {warning}")


def own_pick(record: dict | None, records: dict[str, dict]) -> str | None:
    """The label Pin should write, or None if this node picked nothing.

    What a node adds is the data layer's own record; what it was handed came
    through chain JSON and is always a copy. Without the distinction, a node
    set to None, or one that skipped a duplicate, pinned the upstream pick.
    """
    if any(record is candidate for candidate in records.values()):
        return record["label"]
    return None


def readout_text(
    summary: str,
    detail: str = "",
    warnings: list[str] | None = None,
) -> str:
    """The text a node shows on its own face, as up to two lines.

    A prompt-composition pack whose output you cannot see without wiring a
    separate preview node is guessing, so every node shows what it actually
    produced. ``summary`` is a short line naming what this node resolved
    (see ``stylebook_core.resolved_summary``) -- short by construction, so
    it is never the thing that gets truncated. ``detail`` is further text
    (see ``stylebook_core.readout_detail``); Sheet passes only ``summary``,
    since its own summary already is the whole readout.

    Warnings win the whole space when there are any, because a warning
    explains why the output is not what was expected.
    """
    if warnings:
        text = " | ".join(warnings)
    else:
        text = "\n".join(part for part in (summary, detail) if part)
    text = text or "(nothing applied yet)"
    if len(text) > READOUT_LIMIT:
        # Truncate from the tail, so the short summary line -- and the
        # start of detail, which is where the user's own subject used
        # to eat the whole budget -- always survive intact.
        text = text[:READOUT_LIMIT - 1].rstrip() + "\u2026"
    return text


def resolved_ui(
    prompt: str,
    *,
    readout: str,
    style: str | None = None,
    artist: str | None = None,
    modifier: str | None = None,
    axis: str | None = None,
    styles: str | None = None,
    cycle_pool: dict | None = None,
) -> dict[str, list[str]]:
    """The node's ``ui`` output: what it resolved, for its face, Copy and Pin.

    ``prompt`` is the full, untruncated text -- what "Copy resolved prompt"
    puts on the clipboard, since ``readout``, the node-face text, is capped
    and a copy button that copies a "..." is not the point of one. ``style``/
    ``artist``/``modifier``/``axis`` are this node's own pick, whichever of
    them apply, and are what "Pin this pick" writes back into this node's
    own widgets. ``styles`` is Sheet's drawn list, one label per line, which
    Pin writes into its ``styles`` box. Blend sets none of them: a blended
    style is a synthetic composite with no widget to write back to.
    ``cycle_pool`` is the ``size`` auto-advance wraps at, with the value of
    each widget that size depends on, so a later filter change voids it.

    ComfyUI caches this with the node's outputs, and identical nodes may
    share one cache entry, so nothing here may name a node. It is JSON text
    because ComfyUI's job list counts every dict in a ``ui`` list as an
    output file.
    """
    return {"stylebook": [json.dumps({
        "prompt": prompt,
        "readout": readout,
        "style": style,
        "artist": artist,
        "modifier": modifier,
        "axis": axis,
        "styles": styles,
        "cycle_pool": cycle_pool,
    })]}
