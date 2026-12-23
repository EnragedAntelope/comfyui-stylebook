/**
 * Frontend tests for js/stylebook_readout.js: the "Copy resolved prompt"
 * and "Pin this pick" context-menu items and the node-face readout, all
 * driven by the `ui` output each node returns.
 */

import { test, before, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { installDom, resetDom } from "./dom.mjs";
import { makeNode } from "./fake_node.mjs";

installDom();

let app;

before(async () => {
  app = await import("./stubs/app.js");
  if (!app.__getExtension("stylebook.readout")) {
    await import("../../js/stylebook_readout.js");
  }
});

beforeEach(() => {
  resetDom();
});

async function setUp(comfyClass, id = "1") {
  const node = makeNode(comfyClass, id);
  await app.__getExtension("stylebook.readout").nodeCreated(node);
  return node;
}

/** What ComfyUI calls on a node when it ran, or replayed from the cache. */
function run(node, resolved) {
  node.onExecuted({ stylebook: [JSON.stringify(resolved)] });
}

function menuFor(node) {
  const options = [];
  node.getExtraMenuOptions({}, options);
  return options;
}

function find(options, contentStart) {
  return options.find((o) => o.content.startsWith(contentStart));
}

// --- Copy present everywhere, Pin only where there is a real pick ----------

const ALL_NODES = ["StylebookStyle", "StylebookArtist", "StylebookModifier", "StylebookSheet", "StylebookBlend"];
const PIN_NODES = new Set(["StylebookStyle", "StylebookArtist", "StylebookModifier", "StylebookSheet"]);

for (const comfyClass of ALL_NODES) {
  test(`${comfyClass}: Copy resolved prompt is always present`, async () => {
    const node = await setUp(comfyClass);
    const copy = find(menuFor(node), "Copy resolved prompt");
    assert.ok(copy, "Copy resolved prompt is missing");
  });

  test(`${comfyClass}: Pin this pick is ${PIN_NODES.has(comfyClass) ? "present" : "absent"}`, async () => {
    const node = await setUp(comfyClass);
    const pin = find(menuFor(node), "Pin this pick");
    if (PIN_NODES.has(comfyClass)) {
      assert.ok(pin, "Pin this pick should be present on this node type");
    } else {
      assert.equal(pin, undefined, "Pin this pick must not appear on this node type");
    }
  });
}

// --- disabled before the first run -----------------------------------------

test("before any run, Copy and Pin are both disabled with a clear label", async () => {
  const node = await setUp("StylebookStyle");
  const options = menuFor(node);
  const copy = find(options, "Copy resolved prompt");
  const pin = find(options, "Pin this pick");
  assert.equal(copy.disabled, true);
  assert.match(copy.content, /not run yet/);
  assert.equal(pin.disabled, true);
  assert.match(pin.content, /not run yet/);
});

// --- output handling ----------------------------------------------------------

function copyEnabled(node) {
  return !find(menuFor(node), "Copy resolved prompt").disabled;
}

test("a run enables Copy and Pin", async () => {
  const node = await setUp("StylebookStyle");
  run(node, { prompt: "Rendered as a cyanotype print.", style: "Cyanotype" });
  const options = menuFor(node);
  const copy = find(options, "Copy resolved prompt");
  const pin = find(options, "Pin this pick");
  assert.equal(copy.disabled, false);
  assert.equal(copy.content, "Copy resolved prompt");
  assert.equal(pin.disabled, false);
  assert.equal(pin.content, "Pin this pick");
});

test("a list input runs the node several times and the last run is shown", async () => {
  const node = await setUp("StylebookStyle");
  node.onExecuted({ stylebook: ['{"readout":"A"}', '{"readout":"B"}'] });
  assert.equal(node.widgets.at(-1).element.textContent, "B");
});

test("an output without our payload keeps the last readout and calls the inherited handler", async () => {
  const node = makeNode("StylebookStyle");
  const seen = [];
  node.onExecuted = (output) => seen.push(output);
  await app.__getExtension("stylebook.readout").nodeCreated(node);
  run(node, { prompt: "a", readout: "A" });
  node.onExecuted(null);
  node.onExecuted({ text: ["x"] });
  assert.equal(node.widgets.at(-1).element.textContent, "A");
  assert.equal(seen.length, 3);
});

test("outputs ComfyUI restores reach the node each locator names", async () => {
  // Returning to a workflow tab rebuilds the nodes and never calls onExecuted.
  const rootNode = await setUp("StylebookStyle", "5");
  const inner = await setUp("StylebookStyle", "5");
  const foreign = { comfyClass: "SomeOtherPack" };
  const graphOf = (nodes) => ({ getNodeById: (id) => nodes[id] ?? null });
  app.app.rootGraph = {
    ...graphOf({ 5: rootNode, 6: foreign }),
    subgraphs: new Map([["uuid-1", graphOf({ 5: inner })]]),
  };
  const output = (readout) => ({ stylebook: [JSON.stringify({ prompt: readout, readout })] });
  app.__getExtension("stylebook.readout").onNodeOutputsUpdated({
    "5": output("root"),
    "6": output("not ours"),
    "7": output("deleted node"),
    "8": { images: [] },
    "uuid-1:5": output("inner"),
    "uuid-2:5": output("deleted subgraph"),
  });
  delete app.app.rootGraph;
  assert.equal(rootNode.widgets.at(-1).element.textContent, "root");
  assert.equal(inner.widgets.at(-1).element.textContent, "inner");
  assert.equal(copyEnabled(inner), true);
});

// --- the node-face readout ----------------------------------------------------

for (const comfyClass of ALL_NODES) {
  test(`${comfyClass}: a run shows its text in one unsaved widget after the declared ones`, async () => {
    const node = await setUp(comfyClass, "7");
    const declared = node.widgets.map((w) => w.name);
    node.computeSize = () => [140, 300];

    run(node, { prompt: "...", readout: "Cyanotype" });
    assert.equal(node.size[1], 300, "the node did not grow to fit the readout");
    node.setSize([140, 500]);
    run(node, { prompt: "...", readout: "Risograph" });

    assert.deepEqual(node.widgets.map((w) => w.name), [...declared, "stylebook_readout"]);
    const widget = node.widgets.at(-1);
    assert.equal(widget.element.textContent, "Risograph");
    assert.equal(widget.serialize, false, "the readout would be saved in widgets_values");
    assert.equal(widget.options.serialize, false, "the readout would be sent as an input");
    assert.equal(node.size[1], 500, "a second run changed the height the user set");
  });
}

test("a frontend without addDOMWidget still gets Copy and Pin", async () => {
  const node = await setUp("StylebookStyle", "7");
  delete node.addDOMWidget;
  run(node, { prompt: "p", style: "Cyanotype", readout: "Cyanotype" });
  assert.equal(find(menuFor(node), "Pin this pick").disabled, false);
});

// --- Copy puts the full untruncated prompt on the clipboard -----------------

test("Copy resolved prompt writes the full prompt, not the truncated node-face readout", async () => {
  const node = await setUp("StylebookStyle", "3");
  const fullPrompt = "x".repeat(500); // longer than the 300-char node-face cap
  run(node, { prompt: fullPrompt, style: "Cyanotype" });

  const written = [];
  Object.defineProperty(globalThis, "navigator", {
    value: { clipboard: { writeText: (text) => { written.push(text); return Promise.resolve(); } } },
    configurable: true,
  });

  const copy = find(menuFor(node), "Copy resolved prompt");
  await copy.callback();
  assert.equal(written.length, 1);
  assert.equal(written[0], fullPrompt);
  assert.equal(written[0].length, 500);
});

// --- Pin writes the resolved label back into this node's own widget --------

test("StylebookStyle: Pin this pick sets mode to Pick and writes the resolved style label", async () => {
  const node = await setUp("StylebookStyle", "5");
  run(node, { prompt: "...", style: "Ligne Claire" });

  const pin = find(menuFor(node), "Pin this pick");
  pin.callback();

  const mode = node.widgets.find((w) => w.name === "mode");
  const style = node.widgets.find((w) => w.name === "style");
  assert.equal(mode.value, "Pick");
  assert.equal(style.value, "Ligne Claire");
});

test("StylebookModifier: Pin this pick sets axis before writing the modifier value", async () => {
  const node = await setUp("StylebookModifier", "6");
  run(node, {
    prompt: "...",
    modifier: "Blue Hour",
    axis: "lighting",
  });

  const pin = find(menuFor(node), "Pin this pick");
  pin.callback();

  const axis = node.widgets.find((w) => w.name === "axis");
  const modifier = node.widgets.find((w) => w.name === "modifier");
  const mode = node.widgets.find((w) => w.name === "mode");
  assert.equal(axis.value, "lighting");
  assert.equal(modifier.value, "Blue Hour");
  assert.equal(mode.value, "Pick");
});

test("StylebookSheet: Pin this pick writes the drawn styles into the styles box", async () => {
  const node = await setUp("StylebookSheet", "7");
  run(node, {
    prompt: "one\ntwo",
    styles: "Cyanotype\nLigne Claire",
  });

  const pin = find(menuFor(node), "Pin this pick");
  pin.callback();

  const styles = node.widgets.find((w) => w.name === "styles");
  assert.equal(styles.value, "Cyanotype\nLigne Claire");
});

// --- composes with another pack's getExtraMenuOptions (Manager's recreate) ----

test("readout menu items appear alongside an inherited Fix node entry", async () => {
  const node = makeNode("StylebookStyle", "9");
  node.getExtraMenuOptions = (_canvas, options) => {
    options.push({ content: "Fix node (recreate)" });
  };
  await app.__getExtension("stylebook.readout").nodeCreated(node);

  const options = menuFor(node);
  assert.ok(find(options, "Fix node (recreate)"), "the inherited menu entry is missing");
  assert.ok(find(options, "Copy resolved prompt"), "readout's menu entry is missing");
});
