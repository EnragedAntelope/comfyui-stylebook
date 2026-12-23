import { app } from "../../scripts/app.js";
import {
  afterHook,
  isStylebookNode,
  setWidgetValue,
  widgetsByName,
} from "./stylebook_shared.js";

/**
 * Auto-advance for Cycle mode.
 *
 * Cycle mode steps through a pool by `cycle_index`, but the index only moves
 * when the user edits it by hand. That makes a category sweep a manual chore:
 * queue, read the result, bump the index, queue again. This extension adds a
 * per-node toggle ("Auto-advance cycle") that advances `cycle_index` by one on
 * every queued run while the node is in Cycle mode, wrapping at the pool
 * size the node's last run reported (stylebook_readout.js keeps it).
 *
 * The advance hangs off the widget's `afterQueued` hook, not off the run's
 * output. ComfyUI serialises every item of a Batch count before any of them
 * executes, so the output arrives after the whole batch is already queued:
 * advancing there ran the same index N times and then jumped by N.
 * `afterQueued` fires once per queued item, which is what makes a batch of N
 * walk N consecutive entries. The output only supplies the pool size to wrap
 * at; before the first run it is unknown, and the backend takes the index
 * modulo the pool anyway, so the widget just counts up.
 *
 * It is a node *property*, not a widget, so it changes nothing about the saved
 * graph schema: old workflows load and run exactly as before. The toggle
 * defaults to ON for any node that has a cycle index (Style / Artist /
 * Modifier), because "Cycle" is expected to actually step through the pool --
 * that is the fix for the "every run stays the same" report. Turn it off from
 * the same menu entry to hold a fixed index. Blend and Sheet have no cycle
 * index, so they never show the toggle.
 */

const EXT_NAME = "stylebook.cycle";
const PROP = "stylebook_auto_advance";

function autoAdvanceOn(node) {
  const props = node.properties || {};
  // Default ON: Cycle mode is expected to step through the pool. An explicit
  // false (set via the menu toggle) is honored; absence means "advance".
  return props[PROP] === undefined ? true : Boolean(props[PROP]);
}

const MARK = " (auto)";

/**
 * Say on the cycle_index widget itself that it moves on its own.
 *
 * A canvas glyph did this, but Nodes 2.0 never calls onDrawForeground. A
 * label shows in both, and the widget is hidden outside Cycle mode. The old
 * mark comes off first, so a name the user gave the widget survives.
 */
function markCycle(node) {
  const widget = widgetsByName(node)["cycle_index"];
  if (!widget) return;
  let label = widget.label || widget.name;
  if (label.endsWith(MARK)) label = label.slice(0, -MARK.length);
  widget.label = autoAdvanceOn(node) ? label + MARK : label;
}

/**
 * The size of the pool set now, or undefined when no run has reported it.
 * A size from before the user changed the filter made a batch loop over the
 * old pool's few entries.
 */
function knownPoolSize(node) {
  const { size, ...filter } = node.__sbResolved?.cycle_pool ?? {};
  const widgets = widgetsByName(node);
  const current = Object.entries(filter).every(([name, value]) => widgets[name]?.value === value);
  return current ? size : undefined;
}

// LiteGraph node modes that do not execute: NEVER (muted) and BYPASS.
const INACTIVE_MODES = new Set([2, 4]);

/** Step `cycle_index` by one, wrapping at the pool size when it is known. */
function advanceCycle(node, cycleWidget, poolSize) {
  if (!autoAdvanceOn(node) || INACTIVE_MODES.has(node.mode)) return;
  const modeWidget = widgetsByName(node)["mode"];
  if (!modeWidget || modeWidget.value !== "Cycle") return;
  // A pool of one has nowhere to go.
  if (poolSize === 1) return;
  const current = Number(cycleWidget.value) || 0;
  const max = Number(cycleWidget.options && cycleWidget.options.max);
  // Size unknown (first run): the backend takes the index modulo the pool,
  // so count up and only wrap at the widget's own ceiling.
  const next = poolSize > 0
    ? (current + 1) % poolSize
    : (Number.isFinite(max) && current >= max ? 0 : current + 1);
  if (next !== current) setWidgetValue(node, cycleWidget, next);
}

function setupCycleNode(node) {
  const cycleWidget = widgetsByName(node)["cycle_index"];
  if (!cycleWidget) return;

  afterHook(node, "getExtraMenuOptions", (_canvas, options) => {
    const on = autoAdvanceOn(node);
    options.push({
      content: on ? "Auto-advance cycle: ON" : "Auto-advance cycle: OFF",
      callback: () => {
        if (!node.properties) node.properties = {};
        node.properties[PROP] = !on;
        markCycle(node);
        node.setDirtyCanvas(true, false);
      },
    });
  });

  afterHook(cycleWidget, "afterQueued", () => {
    advanceCycle(node, cycleWidget, knownPoolSize(node));
  });

  markCycle(node);
  // A loaded or pasted node gets its saved toggle after nodeCreated.
  afterHook(node, "onConfigure", () => markCycle(node));
}

app.registerExtension({
  name: EXT_NAME,
  async nodeCreated(node) {
    if (isStylebookNode(node)) {
      setupCycleNode(node);
    }
  },
});
