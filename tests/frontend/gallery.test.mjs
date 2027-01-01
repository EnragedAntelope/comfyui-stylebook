/**
 * Frontend smoke tests for js/stylebook_gallery.js.
 *
 * Each test is pinned to a bug that actually shipped through a green
 * Python suite (see the table in docs/worklog and ARCHITECTURE.md). This
 * imports the real, unmodified gallery module -- resolve hooks in hooks.mjs
 * redirect its two ComfyUI imports to stubs/, and fake_node.mjs builds
 * LiteGraph-shaped nodes from the schema-derived fixture in
 * fixtures/nodes.json, so a Python rename shows up here as a broken fixture
 * lookup rather than a silent pass.
 *
 * Honest limit: jsdom has no layout engine, so this proves wiring,
 * visibility, serialization and dialog logic -- not CSS or real pixels.
 */

import { test, before, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installDom, resetDom, settle } from "./dom.mjs";
import { makeNode, widgetByName } from "./fake_node.mjs";

installDom();

const FIXTURES = JSON.parse(
  readFileSync(new URL("./fixtures/nodes.json", import.meta.url), "utf8")
);

let app;
let getExtension;

before(async () => {
  app = await import("./stubs/app.js");
  const ext0 = app.__getExtension("stylebook.gallery");
  if (!ext0) {
    await import("../../js/stylebook_gallery.js");
  }
  getExtension = () => app.__getExtension("stylebook.gallery");
  assert.ok(getExtension(), "stylebook.gallery never registered");
});

beforeEach(() => {
  resetDom();
});

function findWidget(node, name) {
  const widget = widgetByName(node, name);
  assert.ok(widget, `no widget named ${name} on ${node.comfyClass}`);
  return widget;
}

function isVisible(widget) {
  return widget.hidden !== true && widget.type !== "stylebook_hidden";
}

// --- 1. every picker node gets its button ----------------------------------

const BUTTON_LABEL = {
  StylebookStyle: "Open style gallery",
  StylebookArtist: "Open artist reference",
  StylebookModifier: "Open modifier gallery",
  StylebookSheet: "Choose styles",
};

for (const [comfyClass, label] of Object.entries(BUTTON_LABEL)) {
  test(`${comfyClass} gets its picker button attached`, async () => {
    const node = makeNode(comfyClass);
    await getExtension().nodeCreated(node);
    const button = node.widgets.find((w) => w.name === label);
    assert.ok(button, `${comfyClass} is missing its "${label}" button`);
    assert.equal(typeof button.callback, "function");
  });
}

// --- 2 & 4. mode Random -> Pick -> Random restores every hidden widget -----

test("StylebookStyle: mode Random -> Pick -> Random restores every widget, seed and control together", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);

  const mode = findWidget(node, "mode");
  const style = findWidget(node, "style");
  const category = findWidget(node, "category");
  const cycleIndex = findWidget(node, "cycle_index");
  const seed = findWidget(node, "seed");
  const control = findWidget(node, "control_after_generate");

  // Default is Random: pick widget hidden, pool filters + seed shown.
  assert.equal(mode.value, "Random");
  assert.equal(isVisible(style), false, "style should start hidden in Random mode");
  assert.equal(isVisible(category), true);
  assert.equal(isVisible(seed), true);
  assert.equal(isVisible(control), true);

  mode.value = "Pick";
  mode.callback("Pick", {}, node);

  assert.equal(isVisible(style), true, "style should show in Pick mode");
  assert.equal(isVisible(category), false, "category is unused in Pick mode");
  assert.equal(isVisible(cycleIndex), false);
  assert.equal(isVisible(seed), false, "seed is unused in Pick mode");
  assert.equal(isVisible(control), false, "control_after_generate must hide with seed");

  mode.value = "Random";
  mode.callback("Random", {}, node);

  assert.equal(isVisible(style), false, "style hides again back in Random mode");
  assert.equal(isVisible(category), true);
  assert.equal(isVisible(seed), true);
  assert.equal(isVisible(control), true);

  // The actual regression: toggling back to Pick a second time must bring
  // the dropdown back. showWidget used to leave the zero-size computeSize
  // stub in place after a hide/show round-trip, so the widget's type field
  // never returned to "combo" and the control stayed invisible forever.
  mode.value = "Pick";
  mode.callback("Pick", {}, node);
  assert.equal(isVisible(style), true, "style must return after a second Pick toggle");
  assert.equal(style.type, "combo", "style widget type must be fully restored, not stuck hidden");
});

test("a loaded Pick node shows its picker without a canvas draw (Nodes 2.0)", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  assert.equal(isVisible(findWidget(node, "style")), false);

  // What LiteGraph's configure() does: values land with no callback.
  findWidget(node, "mode").value = "Pick";
  node.onConfigure({});

  assert.equal(isVisible(findWidget(node, "style")), true, "style must show in a loaded Pick node");
  assert.equal(isVisible(findWidget(node, "seed")), false, "seed is unused in Pick mode");
});

// --- 3. picker button never lands in widgets_values -------------------------

test("StylebookStyle: the picker button is excluded from serialization", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  const button = findWidget(node, "Open style gallery");
  assert.equal(button.serialize, false);
  assert.equal(button.serializeValue, undefined);
});

// --- 5. axis narrowing resets an out-of-axis modifier value -----------------

test("StylebookModifier: changing axis narrows modifier.options.values and resets an out-of-axis value to Off", async () => {
  const { MODIFIER_LABELS_BY_AXIS } = await import("../../js/stylebook_data.js");
  const node = makeNode("StylebookModifier");
  await getExtension().nodeCreated(node);

  const axis = findWidget(node, "axis");
  const modifier = findWidget(node, "modifier");

  assert.equal(axis.value, "lighting");
  const lightingLabel = MODIFIER_LABELS_BY_AXIS.lighting[0];
  modifier.value = lightingLabel;

  axis.value = "era";
  axis.callback("era", {}, node);

  assert.deepEqual(
    modifier.options.values,
    ["Off", ...MODIFIER_LABELS_BY_AXIS.era],
    "modifier options must narrow to the new axis"
  );
  assert.equal(
    modifier.value,
    "Off",
    "a value from the old axis must reset rather than silently persist outside its own options"
  );
});

// --- 6. dialog opens, filters by search, closes on Escape -------------------

test("StylebookStyle: picker opens, search narrows results, Escape closes and returns focus", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  const button = findWidget(node, "Open style gallery");

  document.body.focus?.();
  button.callback();
  await settle();

  const overlay = document.querySelector(".stylebook-overlay");
  assert.ok(overlay, "picker did not open");
  const tilesBefore = document.querySelectorAll(".stylebook-tile").length;
  assert.ok(tilesBefore > 100, "expected the full style pool on the All tab");

  const search = document.querySelector(".stylebook-search");
  assert.ok(search);
  search.value = "Cyanotype";
  search.dispatchEvent(new window.Event("input", { bubbles: true }));
  // The search box is debounced, so the grid rebuilds a beat after the
  // keystroke rather than during it.
  await settle(150);

  const tilesAfter = document.querySelectorAll(".stylebook-tile");
  assert.equal(tilesAfter.length, 1, "search should narrow to the one matching style");
  assert.match(tilesAfter[0].textContent, /Cyanotype/);

  overlay.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  assert.equal(document.querySelector(".stylebook-overlay"), null, "Escape did not close the dialog");
});

test("reopening keeps the query visible in the search box, not just in the grid", async () => {
  // The picker remembers its filter across close/reopen, but build()
  // made a fresh, empty input: the grid stayed narrowed under a blank box.
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  const button = findWidget(node, "Open style gallery");
  button.callback();
  await settle();

  const search = document.querySelector(".stylebook-search");
  search.value = "Cyanotype";
  search.dispatchEvent(new window.Event("input", { bubbles: true }));
  await settle(150);
  document.querySelector(".stylebook-overlay")
    .dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));

  button.callback();
  await settle();
  const reopened = document.querySelector(".stylebook-search");
  assert.equal(reopened.value, "Cyanotype", "the reopened search box should show the remembered query");
  assert.equal(document.querySelectorAll(".stylebook-tile").length, 1, "and the grid should match it");
  assert.equal(reopened.selectionStart, 0, "the restored query should be selected");
  assert.equal(reopened.selectionEnd, "Cyanotype".length, "so the first keystroke replaces it");
});

test("typing a name and pressing Enter at once picks the match, not the first tile", async () => {
  // The search is debounced, and Enter used to read the list it was about
  // to replace: "cyanotype" + Enter picked 1-Bit Monochrome.
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  findWidget(node, "Open style gallery").callback();
  await settle();
  const search = document.querySelector(".stylebook-search");
  search.value = "cyanotype";
  search.dispatchEvent(new window.Event("input", { bubbles: true }));
  search.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  assert.equal(findWidget(node, "style").value, "Cyanotype");
});

test("a stray space is ignored, and words match in any order only when the phrase does not", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  findWidget(node, "Open style gallery").callback();
  await settle();
  const search = document.querySelector(".stylebook-search");
  const find = async (query) => {
    search.value = query;
    search.dispatchEvent(new window.Event("input", { bubbles: true }));
    await settle(150);
    return Array.from(document.querySelectorAll(".stylebook-tile-label"))
      .map((el) => el.textContent);
  };
  assert.deepEqual(await find("cyanotype "), ["Cyanotype"]);
  assert.ok((await find("print woodblock")).includes("Woodblock Print"));
  const deco = await find("art deco");
  assert.ok(deco.length > 0 && deco.length < 10, `"art deco" found ${deco.length}`);
  assert.deepEqual(await find("cyanotype zzqq"), []);
  search.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
});

test("opening the picker builds the grid once", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  const button = findWidget(node, "Open style gallery");
  button.callback();
  await settle();
  const close = () => document.querySelector(".stylebook-search")
    .dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  close();

  const create = document.createElement;
  let labels = 0;
  document.createElement = function (tag) {
    const element = create.call(this, tag);
    if (tag === "span") labels += 1;
    return element;
  };
  try {
    button.callback();
  } finally {
    document.createElement = create;
  }
  const tiles = document.querySelectorAll(".stylebook-tile").length;
  assert.ok(tiles > 100);
  assert.ok(labels < tiles * 2, `${labels} spans built for ${tiles} tiles`);
  close();
});

// --- 6b. Tab stays inside the dialog ---------------------------------------

test("Tab wraps at both ends instead of walking onto the canvas behind", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  findWidget(node, "Open style gallery").callback();
  await settle();

  const overlay = document.querySelector(".stylebook-overlay");
  assert.ok(overlay, "picker did not open");

  // Tiles and rows carry tabIndex -1 on purpose: the arrow keys drive
  // those, so Tab must not step through 550 of them.
  const focusable = Array.from(
    overlay.querySelectorAll('input, button, [tabindex]:not([tabindex="-1"])')
  );
  assert.ok(focusable.length > 1, "expected several tabbable controls");
  const first = focusable[0];
  const last = focusable[focusable.length - 1];

  const tab = (shiftKey) =>
    overlay.dispatchEvent(
      new window.KeyboardEvent("keydown", { key: "Tab", shiftKey, bubbles: true })
    );

  last.focus();
  tab(false);
  assert.equal(document.activeElement, first, "Tab off the last control should wrap to the first");

  first.focus();
  tab(true);
  assert.equal(document.activeElement, last, "Shift+Tab off the first control should wrap to the last");

  // Focus already outside the overlay (a click on the canvas, say) is
  // pulled back in rather than left there.
  document.body.focus();
  tab(false);
  assert.ok(overlay.contains(document.activeElement), "Tab should pull focus back into the dialog");

  overlay.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
});

test("a focused control keeps its keys, and rebuilding the dialog keeps focus in it", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  findWidget(node, "Open style gallery").callback();
  await settle();
  const overlay = document.querySelector(".stylebook-overlay");
  const press = (target, key, extra = {}) => {
    const event = new window.KeyboardEvent("keydown", {
      key, bubbles: true, cancelable: true, ...extra,
    });
    target.dispatchEvent(event);
    return event;
  };
  const focusedTile = () => document.querySelector(".stylebook-tile.focused");
  const before = findWidget(node, "style").value;

  // The sort list is a native control: arrows step it, not the grid.
  const sort = overlay.querySelector(".stylebook-sort");
  const first = focusedTile();
  assert.equal(press(sort, "ArrowDown").defaultPrevented, false);
  assert.equal(focusedTile(), first, "the sort list's arrows moved the grid");

  // Enter mid-composition confirms the IME candidate, not a tile.
  press(overlay.querySelector(".stylebook-search"), "Enter", { isComposing: true });
  assert.ok(document.querySelector(".stylebook-overlay"), "an IME Enter picked a tile");

  // Enter on a tab opens it, and focus stays on the rebuilt tab.
  const tab = Array.from(overlay.querySelectorAll(".stylebook-tab"))
    .find((t) => t.textContent === "Photography");
  tab.focus();
  press(tab, "Enter");
  assert.equal(findWidget(node, "style").value, before, "Enter on a tab picked a tile");
  assert.equal(document.activeElement.textContent, "Photography");
  assert.ok(document.activeElement.classList.contains("active"));

  // Arrowing off the tab hands Enter back to the grid.
  press(document.activeElement, "ArrowRight");
  assert.equal(document.activeElement.getAttribute("role"), "listbox");
  const label = focusedTile().querySelector(".stylebook-tile-label").textContent;
  press(document.activeElement, "Enter");
  assert.equal(findWidget(node, "style").value, label);
});

test("toggling a tile in the Sheet picker keeps focus inside the dialog", async () => {
  const node = makeNode("StylebookSheet");
  await getExtension().nodeCreated(node);
  findWidget(node, "Choose styles").callback();
  await settle();
  const tile = document.querySelector(".stylebook-tile");
  tile.focus();
  tile.click();
  assert.equal(document.activeElement.getAttribute("role"), "listbox");
  document.activeElement.dispatchEvent(
    new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true })
  );
  assert.equal(document.querySelector(".stylebook-overlay"), null);
});

test("Tab in the middle of the dialog is left alone", async () => {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  findWidget(node, "Open style gallery").callback();
  await settle();

  const overlay = document.querySelector(".stylebook-overlay");
  const focusable = Array.from(
    overlay.querySelectorAll('input, button, [tabindex]:not([tabindex="-1"])')
  );
  assert.ok(focusable.length > 2, "need a middle element for this to mean anything");

  const middle = focusable[1];
  middle.focus();
  const event = new window.KeyboardEvent("keydown", {
    key: "Tab", bubbles: true, cancelable: true,
  });
  overlay.dispatchEvent(event);
  assert.equal(event.defaultPrevented, false, "the browser should handle an interior Tab");
  assert.equal(document.activeElement, middle, "focus should not have been moved by us");

  overlay.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
});

// --- 7. a fresh node is widened to a legible minimum ------------------------

test("a fresh node narrower than MIN_NODE_WIDTH is widened", async () => {
  const node = makeNode("StylebookStyle");
  node.size = [140, 80];
  await getExtension().nodeCreated(node);
  assert.equal(node.size[0], 420);
});

test("a node type with no widget setup (Blend) still gets widened, without throwing", async () => {
  const node = makeNode("StylebookBlend");
  node.size = [140, 80];
  await getExtension().nodeCreated(node);
  assert.equal(node.size[0], 420);
});

// --- 8. the stylesheet is injected exactly once -----------------------------

test("setup() injects the stylesheet link exactly once across repeated calls", async () => {
  await getExtension().setup();
  await getExtension().setup();
  const links = document.querySelectorAll("link[data-stylebook-css]");
  assert.equal(links.length, 1);
});

// --- 9. every widget name the JS reads by name exists in the fixture -------

const NAMES_READ_BY_NAME = {
  StylebookStyle: ["mode", "style", "category", "tag_filter", "cycle_index", "seed", "control_after_generate"],
  StylebookArtist: ["mode", "artist", "category", "tag_filter", "cycle_index", "seed", "control_after_generate"],
  StylebookModifier: ["axis", "mode", "modifier", "seed", "control_after_generate", "cycle_index"],
  StylebookSheet: ["styles"],
};

for (const [comfyClass, names] of Object.entries(NAMES_READ_BY_NAME)) {
  test(`${comfyClass}: every widget name the frontend reads by name exists in fixtures/nodes.json`, () => {
    const fixtureNames = new Set((FIXTURES[comfyClass] || []).map((w) => w.name));
    for (const name of names) {
      assert.ok(
        fixtureNames.has(name),
        `${comfyClass} fixture is missing "${name}" -- ` +
          `either the Python schema was renamed or WIDGET_ORDER is stale`
      );
    }
  });
}

// --- 10. ordering: one rule, implemented in two languages ------------------

/**
 * The comparator the gallery uses, rebuilt here rather than exported.
 *
 * Keeping it private to the module under test is the point: if
 * stylebook_gallery.js changes its collator options, this copy stops
 * matching and the cross-check below fails, which is exactly the alarm
 * we want. An exported comparator shared with the test would prove only
 * that a function equals itself.
 */
const collator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });
const compare = (a, b) => collator.compare(a, b) || (a < b ? -1 : a > b ? 1 : 0);

test("Python and JS agree on order: re-sorting ALL_STYLE_LABELS with the JS comparator is a no-op", async () => {
  // ALL_STYLE_LABELS is emitted by scripts/generate_js_data.py in
  // data/ordering.py's order. If label_sort_key and Intl.Collator ever
  // disagree on a shipped label, this is where it surfaces -- otherwise
  // the dropdown and the gallery would quietly diverge.
  const { ALL_STYLE_LABELS } = JSON.parse(
    readFileSync(new URL("../../js/stylebook_data.json", import.meta.url), "utf8")
  );
  assert.ok(ALL_STYLE_LABELS.length > 100, "generated data looks empty");
  const resorted = ALL_STYLE_LABELS.slice().sort(compare);
  const drift = ALL_STYLE_LABELS.findIndex((label, i) => label !== resorted[i]);
  assert.equal(
    drift, -1,
    drift === -1
      ? ""
      : `data/ordering.py and Intl.Collator disagree at index ${drift}: ` +
        `Python put "${ALL_STYLE_LABELS[drift]}" there, JS wants "${resorted[drift]}"`
  );
});

async function openStyleGallery() {
  const node = makeNode("StylebookStyle");
  await getExtension().nodeCreated(node);
  widgetByName(node, "Open style gallery").callback();
  await settle();
  const overlay = document.querySelector(".stylebook-overlay");
  assert.ok(overlay, "picker did not open");
  return overlay;
}

const tileLabels = () =>
  Array.from(document.querySelectorAll(".stylebook-tile-label > span"))
    .map((el) => el.textContent);

const findTab = (overlay, name) =>
  Array.from(overlay.querySelectorAll(".stylebook-tab"))
    .find((t) => t.textContent === name);

const clickTab = (overlay, name) => {
  const tab = findTab(overlay, name);
  assert.ok(tab, `no "${name}" tab`);
  tab.click();
};

/*
 * What data/versions.py says this release added to the style gallery.
 *
 * The three New-tab tests below used to assert `newCount > 0`, which
 * silently assumed every release ships at least one *style*. An
 * artists-only release made all three go red while the product was
 * behaving correctly -- both the picker and the public gallery already
 * hide the tab when nothing is new. A test that fails on correct
 * behaviour trains people to edit the test.
 *
 * So each test now branches on the data: with new styles, assert the tab
 * holds exactly them; with none, assert the tab is absent. Both branches
 * are real behaviour, and neither depends on what this release happened
 * to contain.
 */
async function newStyleLabels() {
  const { NEW_RELEASE } = await import("../../js/stylebook_data.js");
  const { STYLE_DATA_BY_CATEGORY } = JSON.parse(
    readFileSync(new URL("../../js/stylebook_data.json", import.meta.url), "utf8")
  );
  const labels = new Set();
  for (const data of Object.values(STYLE_DATA_BY_CATEGORY)) {
    data.labels.forEach((label, i) => {
      if (data.added[i] === NEW_RELEASE) labels.add(label);
    });
  }
  return { NEW_RELEASE, labels };
}

test("the All tab lists every style alphabetically, not grouped by category", async () => {
  await openStyleGallery();
  const labels = tileLabels();
  assert.ok(labels.length > 100, "All tab rendered almost nothing");
  assert.deepEqual(labels, labels.slice().sort(compare));
  // Data order used to put "Aerial Photography" (photography, first
  // category) ahead of "3D Matte Painting"; numeric-leading names now
  // lead the list, in numeric order.
  assert.equal(labels[0], "1-Bit Monochrome");
});

test("a category tab lists its own styles alphabetically", async () => {
  const overlay = await openStyleGallery();
  clickTab(overlay, "Art Movements");
  const labels = tileLabels();
  assert.ok(labels.length > 20, "Art Movements tab rendered almost nothing");
  assert.deepEqual(labels, labels.slice().sort(compare));
});

test("the artist reference is alphabetical too", async () => {
  const node = makeNode("StylebookArtist");
  await getExtension().nodeCreated(node);
  widgetByName(node, "Open artist reference").callback();
  const names = Array.from(document.querySelectorAll(".stylebook-row-name"))
    .map((el) => el.textContent);
  assert.ok(names.length > 100, "artist reference rendered almost nothing");
  assert.deepEqual(names, names.slice().sort(compare));
});

test("search ignores accents in both the query and the entry", async () => {
  const node = makeNode("StylebookArtist");
  await getExtension().nodeCreated(node);
  widgetByName(node, "Open artist reference").callback();
  const search = document.querySelector(".stylebook-search");
  for (const query of ["Rene Magritte", "RENE\u0301 MAGRITTE"]) {
    search.value = query;
    search.dispatchEvent(new window.Event("input", { bubbles: true }));
    await settle(150);
    const names = Array.from(document.querySelectorAll(".stylebook-row-name"))
      .map((el) => el.textContent);
    assert.deepEqual(names, ["Ren\u00e9 Magritte"], query);
  }
});

test("the modifier reference stays in data order, so the era axis reads chronologically", async () => {
  const node = makeNode("StylebookModifier");
  await getExtension().nodeCreated(node);
  widgetByName(node, "Open modifier gallery").callback();
  await settle();
  const names = Array.from(document.querySelectorAll(".stylebook-row-name"))
    .map((el) => el.textContent);
  assert.ok(names.length > 20, "modifier reference rendered almost nothing");
  assert.notDeepEqual(
    names, names.slice().sort(compare),
    "modifiers must NOT be alphabetical -- the era axis is chronological"
  );
});

// --- 10b. the modifier picker is one layout on every tab -----------------

/*
 * Every modifier has a rendered tile since 0.15.0, so the picker is rows
 * with a thumbnail everywhere -- on each axis tab, on All and Yours, and
 * in search results. These tests assert the opposite of what they did in
 * 0.14.0, when three axes were tiles and three were text.
 */

async function openModifierPicker() {
  const node = makeNode("StylebookModifier");
  await getExtension().nodeCreated(node);
  widgetByName(node, "Open modifier gallery").callback();
  await settle();
  return document.querySelector(".stylebook-overlay");
}

function tabNamed(overlay, name) {
  return Array.from(overlay.querySelectorAll(".stylebook-tab"))
    .find((t) => t.textContent === name);
}

test("every tab of the modifier picker draws rows and never a tile", async () => {
  const overlay = await openModifierPicker();
  const grid = overlay.querySelector('[role="listbox"]');

  // All, one formerly-tiled axis, and one formerly-text axis. Before
  // 0.15.0 the middle one was the odd tab out.
  // "Colour Grade" on both surfaces: the picker used to title-case the
  // axis key into "Color Grade" while the public page carried a
  // spelled-out map. Both now read data.modifiers.AXIS_LABELS.
  for (const tab of [null, "Lighting", "Era", "Mood", "Colour Grade"]) {
    if (tab) {
      const el = tabNamed(overlay, tab);
      assert.ok(el, `the ${tab} tab should exist`);
      el.click();
      await settle();
    }
    const where = tab || "All";
    assert.ok(grid.classList.contains("stylebook-list"), `${where} should be a list`);
    assert.ok(!grid.classList.contains("stylebook-grid"), `${where} should not be a grid`);
    assert.equal(overlay.querySelectorAll(".stylebook-tile").length, 0,
      `${where} should draw no tiles`);
    assert.ok(overlay.querySelectorAll(".stylebook-row").length > 5,
      `${where} should draw rows`);
  }
});

test("a modifier row carries art on every axis, including one that had none", async () => {
  const overlay = await openModifierPicker();
  const grid = overlay.querySelector('[role="listbox"]');
  assert.ok(grid.classList.contains("with-art"),
    "the grid needs .with-art or the CSS opens no column for the thumbnail");

  // Era had no tile at all in 0.14.0. The art element must be built for
  // it regardless of whether jsdom can resolve the atlas image.
  for (const tab of ["Lighting", "Era", "Period Dress"]) {
    const el = tabNamed(overlay, tab);
    if (!el) continue;
    el.click();
    await settle();
    const row = overlay.querySelector(".stylebook-row");
    assert.ok(row.querySelector(".stylebook-row-art"),
      `a ${tab} row should carry a .stylebook-row-art`);
  }
});

test("a modifier row shows its descriptor inline, not only in a tooltip", async () => {
  // The tile grid could only put the descriptor in `title`. A row shows
  // it, which is the reason rows won over tiles for this picker.
  const overlay = await openModifierPicker();
  tabNamed(overlay, "Lighting").click();
  await settle();
  const detail = overlay.querySelector(".stylebook-row .stylebook-row-detail");
  assert.ok(detail, "a modifier row should have a detail cell");
  assert.ok(detail.textContent.length > 20,
    "the detail cell should hold the prose, not a label");
});

test("a search result still carries its thumbnail", async () => {
  // The regression this revision exists to fix: activePreviews() returned
  // false whenever a query was present, so searching dropped the pictures
  // off every modifier that had one.
  const overlay = await openModifierPicker();
  const search = overlay.querySelector(".stylebook-search");
  assert.ok(search, "the picker should have a search box");
  search.value = "grain";
  search.dispatchEvent(new window.Event("input", { bubbles: true }));
  // Debounced, like the style gallery's search test above.
  await settle(150);
  const grid = overlay.querySelector('[role="listbox"]');
  assert.ok(grid.classList.contains("with-art"),
    "a search result must keep the thumbnail column");
  const row = overlay.querySelector(".stylebook-row");
  assert.ok(row, "the search should have matched something");
  assert.ok(row.querySelector(".stylebook-row-art"),
    "a searched row must still carry its art");
});

test("the artist picker's rows are untouched: no art column", async () => {
  // The artist corpus has descriptors and no pictures, so its rows must
  // not gain an empty 128px column from the modifier picker's CSS.
  const node = makeNode("StylebookArtist");
  await getExtension().nodeCreated(node);
  widgetByName(node, "Open artist reference").callback();
  await settle();
  const overlay = document.querySelector(".stylebook-overlay");
  const grid = overlay.querySelector('[role="listbox"]');
  assert.ok(grid.classList.contains("stylebook-list"), "the artist picker is a list");
  assert.ok(!grid.classList.contains("with-art"),
    "the artist picker must not claim an art column");
  assert.equal(overlay.querySelectorAll(".stylebook-row-art").length, 0);
});

test("arrow keys move by exactly one on every modifier axis", async () => {
  // columnCount() returns 1 for a list. Now that no axis is a tile grid,
  // ArrowDown steps one row on the axis that used to be a grid too.
  const overlay = await openModifierPicker();
  const grid = overlay.querySelector('[role="listbox"]');

  for (const tab of ["Era", "Lighting"]) {
    tabNamed(overlay, tab).click();
    await settle();
    const first = grid.children[0];
    overlay.dispatchEvent(
      new window.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true })
    );
    assert.ok(!first.classList.contains("focused"),
      `ArrowDown should have moved focus off the first row on ${tab}`);
    assert.ok(grid.children[1].classList.contains("focused"),
      `on ${tab}, ArrowDown moves by exactly one`);
  }
});

test("the footer hint appears on every modifier tab", async () => {
  // It explains the fixed base render every thumbnail deviates from,
  // which is now true of every tab rather than three of them.
  const overlay = await openModifierPicker();
  const hint = () => overlay.querySelector(".stylebook-footer-hint");
  assert.ok(hint(), "the hint should show on All");
  assert.match(hint().textContent, /base render/);

  for (const tab of ["Finish", "Mood"]) {
    tabNamed(overlay, tab).click();
    await settle();
    assert.ok(hint(), `the hint should show on ${tab}`);
  }
});

test("the style gallery is unaffected: still one grid, still previews", async () => {
  const overlay = await openStyleGallery();
  const grid = overlay.querySelector('[role="listbox"]');
  assert.ok(grid.classList.contains("stylebook-grid"));
  assert.ok(overlay.querySelectorAll(".stylebook-tile").length > 100);
});

// --- 11. the category chip appears only where the tab strip does not -------

test("the category chip shows in All, in search results, and not in a category tab", async () => {
  const overlay = await openStyleGallery();
  const chips = () => document.querySelectorAll(".stylebook-tile-cat");

  assert.ok(chips().length > 100, "All tab should caption every tile with its category");
  assert.ok(
    document.querySelector(".stylebook-grid").classList.contains("with-category"),
    "the grid must carry .with-category, or the fixed row height clips the chip"
  );
  const first = chips()[0];
  assert.equal(first.getAttribute("aria-hidden"), "true",
    "the chip duplicates the tile's accessible name and must not be announced");
  assert.ok(first.textContent.length > 0, "chip rendered empty");

  clickTab(overlay, "Art Movements");
  assert.equal(chips().length, 0, "a category tab already names the category");
  assert.ok(
    !document.querySelector(".stylebook-grid").classList.contains("with-category"),
    "the row height must shrink back when the chip is gone"
  );

  const search = overlay.querySelector(".stylebook-search");
  search.value = "print";
  search.dispatchEvent(new window.Event("input", { bubbles: true }));
  await settle(150);
  assert.ok(chips().length > 0,
    "a search spans every category, so results need the caption back");
});

// --- 12. the scene badge ---------------------------------------------------

test("a scene style is badged, and the badge lives inside the art box", async () => {
  const overlay = await openStyleGallery();
  const badges = document.querySelectorAll(".stylebook-tile-scene");

  assert.ok(badges.length > 10, "no scene badges rendered at all");
  // The whole point of the design: it must not occupy a tile row, because
  // tile height is fixed by grid-auto-rows and a new row clips the label.
  for (const badge of badges) {
    assert.ok(
      badge.parentElement.classList.contains("stylebook-tile-art"),
      "the badge must be overlaid on the art, not added as a tile row"
    );
  }
  assert.equal(badges[0].getAttribute("aria-hidden"), "true",
    "the tile title already carries the explanation in words");

  const tile = badges[0].closest(".stylebook-tile");
  assert.match(tile.title, /Places your subject in /,
    "a one-word badge needs the tooltip to say what it means");
});

test("scene badges are the exception, not the rule", async () => {
  await openStyleGallery();
  const tiles = document.querySelectorAll(".stylebook-tile").length;
  const badged = document.querySelectorAll(".stylebook-tile-scene").length;
  assert.ok(badged * 4 < tiles,
    "if most styles are badged the badge has stopped meaning anything");
});

test("the artist reference gets no category chip -- its rows already carry a descriptor", async () => {
  const node = makeNode("StylebookArtist");
  await getExtension().nodeCreated(node);
  widgetByName(node, "Open artist reference").callback();
  assert.equal(document.querySelectorAll(".stylebook-tile-cat").length, 0);
});

// --- 15. what shipped in this release --------------------------------------

test("the New tab holds exactly this release's styles, or is absent when there are none", async () => {
  const overlay = await openStyleGallery();
  const { NEW_RELEASE, labels: expected } = await newStyleLabels();
  const name = "New in " + NEW_RELEASE;

  if (expected.size === 0) {
    assert.equal(findTab(overlay, name), undefined,
      "a release that adds no styles must not offer an empty New tab");
    return;
  }

  clickTab(overlay, name);
  const shown = new Set(tileLabels());
  assert.deepEqual(
    Array.from(shown).sort(),
    Array.from(expected).sort(),
    "the New tab must hold exactly what data/versions.py says this release added"
  );
});

test("every tile in the New tab carries the ribbon, and older tiles do not", async () => {
  const overlay = await openStyleGallery();
  const { NEW_RELEASE, labels: expected } = await newStyleLabels();

  if (expected.size === 0) {
    assert.equal(findTab(overlay, "New in " + NEW_RELEASE), undefined,
      "no new styles, so no New tab and nothing to ribbon");
    assert.equal(document.querySelectorAll(".stylebook-tile-new").length, 0,
      "no tile may claim to be new when the release added no styles");
    return;
  }

  clickTab(overlay, "New in " + NEW_RELEASE);
  const tiles = document.querySelectorAll(".stylebook-tile");
  assert.ok(tiles.length > 0);
  for (const tile of tiles) {
    assert.ok(tile.querySelector(".stylebook-tile-new"), "a New tile lost its ribbon");
  }

  // The ribbon is absolutely positioned inside the art box for the same
  // reason the scene badge is: a tile's height is fixed by grid-auto-rows,
  // so a marker occupying a row would clip the label.
  const art = tiles[0].querySelector(".stylebook-tile-art");
  assert.ok(art.querySelector(".stylebook-tile-new"), "the ribbon must live inside the art box");

  clickTab(overlay, "All");
  const ribbons = document.querySelectorAll(".stylebook-tile-new").length;
  const all = document.querySelectorAll(".stylebook-tile").length;
  assert.ok(ribbons > 0 && ribbons < all, "only this release's tiles should be ribboned");
});

test("newest-first sorting puts this release at the top and stays alphabetical inside a release", async () => {
  const overlay = await openStyleGallery();
  const { labels: expected } = await newStyleLabels();

  const sort = overlay.querySelector(".stylebook-sort");
  assert.ok(sort, "no sort control");
  sort.value = "new";
  sort.dispatchEvent(new window.Event("change", { bubbles: true }));

  const tiles = Array.from(document.querySelectorAll(".stylebook-tile"));
  const newCount = document.querySelectorAll(".stylebook-tile-new").length;
  assert.equal(newCount, expected.size,
    "the ribbon count must match what data/versions.py says this release added");
  if (newCount === 0) {
    // Nothing to group at the top, and the sort must still not crash or
    // reorder anything. Restore the module-level preference and stop.
    sort.value = "az";
    sort.dispatchEvent(new window.Event("change", { bubbles: true }));
    return;
  }
  // Every ribboned tile comes before every unribboned one.
  const firstOld = tiles.findIndex((t) => !t.querySelector(".stylebook-tile-new"));
  assert.equal(firstOld, newCount, "newest-first must group this release at the top");

  const newLabels = tiles.slice(0, newCount)
    .map((t) => t.querySelector(".stylebook-tile-label > span").textContent);
  assert.deepEqual(newLabels, newLabels.slice().sort(compare),
    "inside one release the order is still alphabetical");

  // Restore, so the module-level preference does not leak into later tests.
  sort.value = "az";
  sort.dispatchEvent(new window.Event("change", { bubbles: true }));
});

test("a style named after somebody says so in its tooltip", async () => {
  await openStyleGallery();
  const tile = Array.from(document.querySelectorAll(".stylebook-tile"))
    .find((t) => t.querySelector(".stylebook-tile-label > span").textContent
      === "Sirkian Melodrama");
  assert.ok(tile, "Sirkian Melodrama is missing from the gallery");
  assert.match(tile.title, /Named for Douglas Sirk\./,
    "the tile promises an artist; the tooltip has to name them");
});

test("the corpus is fetched, not imported, so ComfyUI does not parse it at app start", async () => {
  // The regression this pins: someone re-adds `export const
  // STYLE_DATA_BY_CATEGORY` to stylebook_data.js for convenience, and
  // every ComfyUI user silently pays 300 KB of parse on every load again,
  // whether or not they have a Stylebook node.
  const eager = readFileSync(
    new URL("../../js/stylebook_data.js", import.meta.url), "utf8"
  );
  assert.ok(eager.length < 32 * 1024,
    `stylebook_data.js is ${eager.length} bytes; the corpus belongs in the .json`);
  for (const name of ["STYLE_DATA_BY_CATEGORY", "ARTIST_DESCRIPTORS", "PREVIEW_INDEX"]) {
    assert.ok(!eager.includes("export const " + name),
      `${name} is back in the eagerly-imported module`);
  }
});

// --- hidden widgets' sockets never take a drag (frontend 1.61) ------------

test("a hidden, unlinked widget socket is parked off the node; others keep their place", async () => {
  const gallery = await import("../../js/stylebook_gallery.js");
  class FakeType {
    getInputPos(slot) {
      return [this.pos[0] + 10, this.pos[1] + 10 + slot];
    }
  }
  await getExtension().beforeRegisterNodeDef(FakeType, { name: "StylebookArtist" });
  const node = makeNode("StylebookArtist");
  await getExtension().nodeCreated(node);
  node.pos = [600, 100];
  assert.equal(isVisible(findWidget(node, "artist")), false, "artist starts hidden in Random");
  node.inputs = [
    { name: "artist", widget: { name: "artist" }, link: null },
    { name: "artist", widget: { name: "artist" }, link: 7 },
    { name: "mode", widget: { name: "mode" }, link: null },
    { name: "style_chain", link: 3 },
  ];
  assert.equal(gallery.isParkedSocket(node, 0), true);
  assert.equal(gallery.isParkedSocket(node, 1), false, "a linked one keeps its place");
  assert.equal(gallery.isParkedSocket(node, 2), false, "a shown widget's socket is untouched");
  assert.equal(gallery.isParkedSocket(node, 3), false, "a real socket is untouched");
  assert.equal(gallery.isParkedSocket({ ...node, isInputConnected: () => true }, 0), false, "the frontend's own answer wins");

  const parked = FakeType.prototype.getInputPos.call(node, 0);
  assert.ok(parked[0] < -1000 && parked[1] < -1000, String(parked));
  assert.deepEqual(FakeType.prototype.getInputPos.call(node, 3), [610, 113]);
});

test("beforeRegisterNodeDef leaves other packs' node types alone", async () => {
  class Other {
    getInputPos() {}
  }
  const original = Other.prototype.getInputPos;
  await getExtension().beforeRegisterNodeDef(Other, { name: "KSampler" });
  assert.equal(Other.prototype.getInputPos, original);
});
