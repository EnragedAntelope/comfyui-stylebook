"""Schema tests for the real (or stubbed) V3 node classes.

``tests/__init__.py`` registers a stand-in for ``comfy_api.latest.io`` before
this module is ever imported, if the real package is not on the path. See
that file for why the ordering matters. On a machine with ComfyUI installed
these assertions run against the genuine API; everywhere else, against the
stub in ``tests/comfy_stub/``.

This used to be ``NodeSchemaTests`` in ``test_engine.py``, gated by
``raise unittest.SkipTest("ComfyUI not installed")`` in its own
``setUpClass`` -- which meant it had never once run in CI, since CI has no
ComfyUI. Moving the stub-registration to package level removes the need for
that skip entirely.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stylebook_nodes import schema_options as opt  # noqa: E402
from stylebook_nodes.node_support import READOUT_LIMIT, readout_text  # noqa: E402
from stylebook_nodes.stylebook_artist import StylebookArtist  # noqa: E402
from stylebook_nodes.stylebook_blend import StylebookBlend  # noqa: E402
from stylebook_nodes.stylebook_modifier import StylebookModifier  # noqa: E402
from stylebook_nodes.stylebook_sheet import StylebookSheet  # noqa: E402
from stylebook_nodes.stylebook_style import StylebookStyle  # noqa: E402

NODES = [StylebookStyle, StylebookArtist, StylebookModifier,
         StylebookBlend, StylebookSheet]

#: Widgets whose DOM/multiline placement makes them sort after every plain
#: widget regardless of schema position -- see schema_options.WIDGET_ORDER.
_TRAILING_MULTILINE = {"user_prompt", "styles"}


class NodeSchemaTests(unittest.TestCase):
    """Structural assertions every node schema must satisfy."""

    def test_every_combo_default_is_in_its_options(self):
        for node in NODES:
            for inp in node.define_schema().inputs:
                options = getattr(inp, "options", None)
                if options is None:
                    continue
                values = getattr(options, "values", options)
                default = getattr(inp, "default", None)
                if values and default is not None:
                    self.assertIn(default, values,
                                  f"{node.__name__}.{inp.id} default not in options")

    def test_every_input_has_a_tooltip(self):
        for node in NODES:
            for inp in node.define_schema().inputs:
                self.assertTrue(getattr(inp, "tooltip", ""),
                                f"{node.__name__}.{inp.id} has no tooltip")

    def test_input_ids_are_unique_per_node(self):
        for node in NODES:
            ids = [inp.id for inp in node.define_schema().inputs]
            self.assertEqual(len(ids), len(set(ids)), f"{node.__name__} dup input")

    def test_node_ids_are_unique(self):
        ids = [n.define_schema().node_id for n in NODES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_node_replays_its_readout_when_cached(self):
        """Without this flag ComfyUI sends nothing for a cached node, so its
        readout stayed blank after a browser reload."""
        for node in NODES:
            self.assertTrue(node.define_schema().has_intermediate_output,
                            node.__name__)

    def test_every_node_has_a_help_page_covering_its_sockets(self):
        """ComfyUI shows js/docs/<node_id>.md in its help panel."""
        for node in NODES:
            schema = node.define_schema()
            page = ROOT / "js" / "docs" / f"{schema.node_id}.md"
            with self.subTest(page=page.name):
                text = page.read_text(encoding="utf-8")
                documented = [line.split("`")[1] for line in text.splitlines()
                              if line.startswith("| `")]
                self.assertEqual(documented, [inp.id for inp in schema.inputs])
                for output in schema.outputs:
                    self.assertIn(f"- `{output.display_name}`:", text)


class WidgetOrderDerivationTests(unittest.TestCase):
    """schema_options.WIDGET_ORDER must still match the live schema.

    Two rules turn a schema's input list into serialised widget order (see
    the comment on WIDGET_ORDER): a seed with control_after_generate
    contributes two entries, and a handful of DOM-backed multiline widgets
    always sort last. This test derives an order from define_schema() under
    those two rules and checks it against the hand-verified constant, so a
    schema change that forgets to update WIDGET_ORDER fails here instead of
    silently drifting from what ComfyUI will actually serialize.
    """

    def _derive(self, node) -> list[str]:
        schema = node.define_schema()
        plain, trailing, seed_name = [], [], None
        for inp in schema.inputs:
            # Only WidgetInput subclasses (Combo/String/Int/Float) put an
            # entry in widgets_values. A socket-only Input, such as the
            # style_chain Custom() type, has no `default` attribute at all
            # in the real API -- that structural gap, not a name list, is
            # what distinguishes a widget from a link-only input here.
            if not hasattr(inp, "default"):
                continue
            if inp.id in _TRAILING_MULTILINE:
                trailing.append(inp.id)
            else:
                plain.append(inp.id)
                if getattr(inp, "control_after_generate", None):
                    seed_name = inp.id
        if seed_name:
            index = plain.index(seed_name)
            plain.insert(index + 1, "control_after_generate")
        return plain + trailing

    def test_widget_order_matches_define_schema(self):
        for node in NODES:
            name = node.define_schema().node_id
            expected = opt.WIDGET_ORDER.get(name)
            if expected is None:
                continue
            with self.subTest(name):
                self.assertEqual(self._derive(node), expected)




class NodeExecuteSmokeTests(unittest.TestCase):
    """Every node's execute() must run end to end.

    Nothing called execute() before, so a fallback import list missing
    filter_pool / filter_artist_pool raised NameError in any context that
    takes the non-relative import path, and no test noticed.
    """

    def _run(self, node, **kwargs):
        return node.execute(**kwargs)

    def _args(self, output):
        return getattr(output, "args", None)

    def test_style_executes(self):
        out = self._run(StylebookStyle, user_prompt="a cat")
        self.assertTrue(self._args(out)[0])
        picked = self._run(StylebookStyle, user_prompt="a cat",
                           mode=opt.MODE_PICK, style="Cyanotype")
        self.assertIn("cat", self._args(picked)[0].lower())

    def test_artist_executes(self):
        out = self._run(StylebookArtist)
        self.assertTrue(self._args(out)[0])
        picked = self._run(StylebookArtist, mode=opt.MODE_PICK,
                           artist="Ansel Adams")
        self.assertIn("Ansel Adams", self._args(picked)[0])

    def test_modifier_executes(self):
        out = self._run(StylebookModifier, axis="lighting",
                        mode=opt.MODE_PICK, modifier="Golden Hour")
        self.assertTrue(self._args(out)[0])

    def test_blend_executes(self):
        out = self._run(StylebookBlend)
        self.assertIsNotNone(self._args(out))

    def test_sheet_executes(self):
        out = self._run(StylebookSheet, user_prompt="a cat", count=3)
        self.assertEqual(len(self._args(out)[0]), 3)

    def _resolved(self, node, **kwargs):
        """The one payload *node* hands the frontend."""
        [payload] = self._run(node, **kwargs).ui["stylebook"]
        # A dict here would be counted as an output file by ComfyUI's job list.
        self.assertIsInstance(payload, str)
        return json.loads(payload)

    def test_every_node_sends_its_face_text(self):
        for node, kwargs, expected in (
            (StylebookStyle, {"mode": opt.MODE_PICK, "style": "Cyanotype"}, "Cyanotype\n"),
            (StylebookArtist, {"mode": opt.MODE_PICK, "artist": "Ansel Adams"}, "Ansel Adams\n"),
            (StylebookModifier, {"axis": "lighting"}, "(nothing applied yet)"),
            (StylebookBlend, {}, "Blend:"),
            (StylebookSheet, {"styles": "Cyanotype"}, "1 styles: Cyanotype"),
        ):
            with self.subTest(node.__name__):
                self.assertTrue(
                    self._resolved(node, **kwargs)["readout"].startswith(expected),
                    self._resolved(node, **kwargs)["readout"])

    def test_readout_text_puts_warnings_first_and_stays_short(self):
        self.assertEqual(readout_text("A", "b", ["w1", "w2"]), "w1 | w2")
        self.assertEqual(readout_text("A", "b"), "A\nb")
        long = readout_text("A", "b" * 1000)
        self.assertTrue(long.startswith("A\nb"))
        self.assertEqual(len(long), READOUT_LIMIT)

    def test_pin_only_gets_what_this_node_picked(self):
        """Regression: a node that added nothing reported the upstream pick,
        so Pin wrote somebody else's choice into it."""
        chain = self._args(self._run(
            StylebookStyle, mode=opt.MODE_PICK, style="Cyanotype"))[2]
        chain = self._args(self._run(
            StylebookArtist, style_chain=chain, mode=opt.MODE_PICK,
            artist="Ansel Adams"))[2]
        chain = self._args(self._run(
            StylebookModifier, style_chain=chain, axis="lighting",
            mode=opt.MODE_PICK, modifier="Golden Hour"))[2]
        for node, field, label, off, extra in (
            (StylebookStyle, "style", "Risograph", opt.NONE, {}),
            (StylebookArtist, "artist", "Saul Leiter", opt.NONE, {}),
            (StylebookModifier, "modifier", "Rim Lighting", opt.OFF,
             {"axis": "lighting"}),
        ):
            args = {"style_chain": chain, "mode": opt.MODE_PICK, **extra}
            self.assertEqual(self._resolved(node, **args, **{field: label})[field], label)
            self.assertIsNone(self._resolved(node, **args, **{field: off})[field])
        repeat = self._resolved(StylebookArtist, style_chain=chain,
                             mode=opt.MODE_PICK, artist="Ansel Adams")
        self.assertIsNone(repeat["artist"], "a refused duplicate is not a pick")

    def test_cycle_pool_names_the_widgets_its_size_depends_on(self):
        """js/stylebook_cycle.js drops the size once one of them changes."""
        for node, filters in (
            (StylebookStyle, {"category": opt.DEFAULTS["category"], "tag_filter": "ink"}),
            (StylebookArtist, {"category": opt.DEFAULTS["artist_category"], "tag_filter": "ink"}),
            (StylebookModifier, {"axis": "lighting"}),
        ):
            pool = dict(self._resolved(node, **filters)["cycle_pool"])
            self.assertGreater(pool.pop("size"), 0)
            self.assertEqual(pool, filters)
            self.assertLessEqual(set(pool), {i.id for i in node.define_schema().inputs})

    def test_empty_sheet_raises_a_named_error(self):
        # An empty list output crashes the next node with a bare IndexError.
        with self.assertRaisesRegex(ValueError, "no style matches"):
            self._run(StylebookSheet, user_prompt="a cat",
                      tag_filter="zzqq-no-such-term")


class NoAlwaysRerunTests(unittest.TestCase):
    """No node may define fingerprint_inputs.

    Returning NaN made every node uncacheable, and because ComfyUI folds
    each ancestor's is_changed value into a node's cache signature, every
    downstream node (the sampler included) re-ran on every queue even with
    nothing changed. Seed and cycle changes still invalidate on their own,
    since they are plain inputs.
    """

    def test_no_node_overrides_fingerprint_inputs(self):
        for node in NODES:
            self.assertNotIn("fingerprint_inputs", vars(node), node.__name__)


if __name__ == "__main__":
    unittest.main()
