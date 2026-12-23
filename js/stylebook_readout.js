import { app } from "../../scripts/app.js";
import {
  afterHook,
  isStylebookNode,
  makeWarn,
  setWidgetValue,
  widgetsByName,
} from "./stylebook_shared.js";

/*
 * The node-face readout, plus "Copy resolved prompt" and "Pin this pick",
 * two context-menu items. All three are driven by the `ui` output every
 * node returns (see resolved_ui in stylebook_nodes/node_support.py).
 *
 * The node-face readout is capped at 300 characters and, for Style/
 * Artist/Modifier/Blend, has the user's own subject collapsed to a
 * literal "[subject]" marker -- useful to glance at, useless to copy.
 * "Copy resolved prompt" reads the full, untruncated text out of the
 * output instead.
 *
 * "Pin this pick" is the answer to a real feature request (found
 * something good on Random, want to keep it) that stops short of a
 * save/preset file: it writes the resolved label straight into this
 * node's own pick widget and flips `mode` to Pick, which is enough for a
 * single-choice node like these three. On Sheet it writes the drawn
 * list into the `styles` box, which freezes a seeded sheet: the seed alone
 * drifts by one entry whenever a release adds a style that outscores one.
 * Blend has no target (a blended style is a synthetic composite, not one
 * named pick), so it gets Copy only.
 */

const EXT_NAME = "stylebook.readout";
const warn = makeWarn(EXT_NAME);

//: comfyClass -> which widget Pin writes its result into, and which field
//: of the output holds that result.
const PIN_TARGETS = {
  StylebookStyle: { widget: "style", field: "style" },
  StylebookArtist: { widget: "artist", field: "artist" },
  StylebookModifier: { widget: "modifier", field: "modifier" },
  StylebookSheet: { widget: "styles", field: "styles" },
};

/**
 * Copy text to the clipboard, working in both a secure context (the
 * normal case; ComfyUI on localhost or https qualifies) and one that
 * is not, where `navigator.clipboard` does not exist at all.
 */
function copyToClipboard(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    return navigator.clipboard.writeText(text);
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.focus();
  textarea.select();
  try {
    // Reports false rather than throwing when the copy did not happen,
    // which is the case this fallback exists for. Returning a resolved
    // promise regardless was how a silent denial looked like a success.
    if (!document.execCommand("copy")) {
      return Promise.reject(new Error("the browser refused the copy"));
    }
  } finally {
    textarea.remove();
  }
  return Promise.resolve();
}

/**
 * Say whether the copy worked.
 *
 * It was fire-and-forget: a clipboard write that a browser silently
 * denied -- which is what happens outside a secure context -- looked
 * exactly like one that succeeded, and there was nothing on screen either
 * way. ComfyUI's own toast is used when it is there, so the message lands
 * where the user already looks for feedback, with a floating pill as the
 * fallback for older frontends.
 */
function notify(message, isError) {
  try {
    const toast = app.extensionManager && app.extensionManager.toast;
    if (toast && typeof toast.add === "function") {
      toast.add({
        severity: isError ? "error" : "success",
        summary: "Stylebook",
        detail: message,
        life: isError ? 5000 : 2000,
      });
      return;
    }
  } catch (_) { /* fall through to the pill */ }

  try {
    const pill = document.createElement("div");
    pill.className = "stylebook-toast" + (isError ? " stylebook-toast-error" : "");
    pill.setAttribute("role", "status");
    pill.textContent = message;
    document.body.appendChild(pill);
    setTimeout(() => pill.remove(), isError ? 5000 : 2000);
  } catch (_) { /* nothing left to try */ }
}

function addMenuItems(node, options) {
  const resolved = node.__sbResolved;
  const hasPrompt = Boolean(resolved && resolved.prompt);

  options.push({
    content: hasPrompt ? "Copy resolved prompt" : "Copy resolved prompt (not run yet)",
    disabled: !hasPrompt,
    callback: () => {
      if (!hasPrompt) return;
      copyToClipboard(resolved.prompt).then(
        () => notify("Resolved prompt copied to the clipboard.", false),
        (error) => {
          warn("copy failed", error);
          notify(
            "Could not copy. Your browser blocks clipboard writes here -- "
            + "the prompt is also shown on the node face.",
            true
          );
        }
      );
    },
  });

  const pin = PIN_TARGETS[node.comfyClass];
  if (!pin) return;

  const value = resolved && resolved[pin.field];
  const missing = resolved ? "nothing picked here" : "not run yet";
  options.push({
    content: value ? "Pin this pick" : `Pin this pick (${missing})`,
    disabled: !value,
    callback: () => {
      if (!value) return;
      const widgets = widgetsByName(node);
      // The axis must land before the pick, or the modifier value gets
      // rejected as outside the widget's current (still old-axis) options.
      if (pin.field === "modifier" && resolved.axis && widgets.axis) {
        setWidgetValue(node, widgets.axis, resolved.axis);
      }
      if (widgets.mode) setWidgetValue(node, widgets.mode, "Pick");
      if (widgets[pin.widget]) setWidgetValue(node, widgets[pin.widget], value);
    },
  });
}

const READOUT_WIDGET = "stylebook_readout";
const READOUT_HEIGHT = 92;

/**
 * Show *text* on the node face, in a widget of our own.
 *
 * ComfyUI's progress text did this until frontend 1.62.3 began removing it
 * when the job ends. A DOM widget draws in the classic view and in Nodes 2.0.
 * The first run creates it, after every declared widget, and it is never
 * saved, so widgets_values keeps its positions.
 */
function showReadout(node, text) {
  if (!text) return;
  if (!node.__sbReadout) {
    if (typeof node.addDOMWidget !== "function") return;
    const element = document.createElement("div");
    element.className = "stylebook-readout";
    const widget = node.addDOMWidget(READOUT_WIDGET, READOUT_WIDGET, element, {
      serialize: false,
      hideOnZoom: false,
      getMinHeight: () => READOUT_HEIGHT,
      getMaxHeight: () => READOUT_HEIGHT,
    });
    // The option keeps it out of the queued prompt, this out of the save.
    widget.serialize = false;
    node.__sbReadout = element;
    // Grow only: a height the user dragged stays.
    const height = node.computeSize()[1];
    if (node.size[1] < height) node.setSize([node.size[0], height]);
  }
  node.__sbReadout.textContent = text;
}

/** Take what a run (or a cached one) resolved for *node* and show it. */
function takeOutput(node, output) {
  // One entry per execution: a list input runs the node several times.
  const record = output?.stylebook?.at(-1);
  if (!record) return;
  const resolved = JSON.parse(record);
  node.__sbResolved = resolved;
  showReadout(node, resolved.readout);
}

app.registerExtension({
  name: EXT_NAME,

  async nodeCreated(node) {
    if (!isStylebookNode(node)) return;
    afterHook(node, "onExecuted", function (output) {
      takeOutput(this, output);
    });
    afterHook(node, "getExtraMenuOptions", function (_canvas, options) {
      addMenuItems(this, options);
    });
  },

  /**
   * ComfyUI put stored outputs back: the user returned to a workflow tab or
   * opened a past job. onExecuted does not run then. Keys are "<node id>", or
   * "<subgraph uuid>:<node id>" inside a subgraph.
   */
  onNodeOutputsUpdated(outputs) {
    for (const [locator, output] of Object.entries(outputs || {})) {
      if (!output?.stylebook) continue;
      try {
        const [id, subgraph] = locator.split(":").reverse();
        const graph = subgraph ? app.rootGraph?.subgraphs?.get(subgraph) : app.rootGraph;
        const node = graph?.getNodeById(id);
        if (isStylebookNode(node)) takeOutput(node, output);
      } catch (error) {
        warn("could not restore a readout", error);
      }
    }
  },
});
