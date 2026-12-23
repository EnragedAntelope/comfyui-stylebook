"""Build and pack the style gallery preview thumbnails.

The gallery shows one rendered thumbnail per style. Keeping 400-plus of
those honest by hand is not possible, so the build is content-addressed:
every tile records a hash of the exact inputs that produced it, and a
tile whose inputs have changed is rebuilt.

    python scripts/build_previews.py --check      # what is stale or missing
    python scripts/build_previews.py --build      # render only those
    python scripts/build_previews.py --build --all       # force everything
    python scripts/build_previews.py --build --only craft_material
    python scripts/build_previews.py --pack       # repack atlases only
    python scripts/build_previews.py --style <id> # redo one bad tile
    python scripts/build_previews.py --contact-sheet   # labelled review sheets
    python scripts/build_previews.py --prune      # drop renders of removed styles

``--check`` is the CI gate. It needs no GPU and no ComfyUI: it compares
the manifest against the data layer and fails when they have drifted, so
adding or editing a style tells you its thumbnail is now a lie.

Rendering needs a running ComfyUI. Point at it with --url, and name the
checkpoint with --model (a filename or a unique substring). It is
required whenever tiles will be rendered: guessing a checkpoint has
already produced hours of plausible-looking, wrong tiles once.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# A maintainer's own local user_styles.json must never make --check
# machine-dependent or reach a rendered preview. Set before any `data`
# import below, since data/user_data.py reads this once at merge time.
os.environ.setdefault("STYLEBOOK_IGNORE_USER_STYLES", "1")

# Imported at module scope, not inside a function: PREVIEW_AXES below is
# derived from it, so the two can never drift apart.
from data.modifiers import AXES  # noqa: E402

SRC_DIR = ROOT / "previews" / "src"
#: Modifier source renders live in their own subdirectory, so a modifier
#: id can never collide with a style id anywhere in the pipeline.
MOD_SRC_DIR = SRC_DIR / "mod"
OUT_DIR = ROOT / "js" / "previews"
MANIFEST = ROOT / "previews" / "manifest.json"

DEFAULT_URL = "http://127.0.0.1:8188"
TILE_SIZE = 256

# Render settings. Changing any of these invalidates every tile, which is
# the point: the manifest hash covers them.
RENDER = {
    "seed": 42,
    "steps": 26,
    "cfg": 3.5,
    "sampler": "euler",
    "scheduler": "beta",
    "width": 1024,
    "height": 1024,
}

# A style is only legible when the subject suits it. Rendering a postage
# stamp, a cereal box or a cross-stitch sampler as "a person in a studio"
# shows the subject, not the style. The subject is part of the tile hash,
# so changing one of these re-renders exactly that category.
CATEGORY_SUBJECT = {
    "photography": "a fully clothed person standing in a plain studio, "
                   "front-facing, centred, waist-up",
    "film_cinema": "a fully clothed person standing in a plain interior, "
                   "front-facing, centred, waist-up",
    "illustration": "a fully clothed person standing, front-facing, centred, "
                    "waist-up",
    "painting": "a fully clothed person seated by a window with a bowl of "
                "fruit on the table beside them",
    "art_movements": "a fully clothed person seated beside a table holding a "
                     "vase of flowers",
    "anime_manga": "a fully clothed character standing, front-facing, "
                   "centred, waist-up",
    "comics": "a fully clothed character standing in a city street, "
              "front-facing, centred",
    "three_d_digital": "a single rendered figure standing on a plain ground "
                       "plane, three-quarter view",
    "print_graphic": "a printed poster of a mountain and a bird, centred on "
                     "a plain background",
    "object_artifact": "a mountain and a flying bird as the pictured subject",
    "craft_material": "a mountain and a flying bird as the worked motif",
    "collage_mixed": "a mountain and a flying bird as the composed subject",
}

FALLBACK_SUBJECT = "a mountain and a flying bird, centred composition"

# --- modifier tiles -------------------------------------------------------
# Every modifier gets a tile of its own. One fixed base render, varied
# only by the modifier, so a tile shows the modifier rather than a style
# fighting it.

#: The axes that get preview tiles: all of them, since 0.15.0. Derived
#: from ``AXES`` rather than listed, so a seventh axis cannot be added
#: without tiles -- which is how ``era``, ``period_dress`` and ``mood``
#: spent 0.14.0 as the picture-less tabs that forced a per-axis layout
#: switch through the JS, the page builder and the picker.
#: ``tests/test_previews.py`` asserts this equality.
PREVIEW_AXES = tuple(AXES)

#: One subject legible under every one of those three axes: skin, cloth,
#: a flat surface to catch a grade, and a receding wall for falloff.
#: Head and shoulders are named explicitly -- a subject ending "waist-up"
#: produced headless figures often enough to have been measured (0.12.0
#: A/B study), and a lighting tile with no face on it shows nothing.
MODIFIER_SUBJECT = (
    "a fully clothed person standing indoors, head and shoulders fully in "
    "frame, looking straight at the camera, a plain table beside them and "
    "a bare wall receding behind"
)

#: The base every modifier tile is a deviation from.
#:
#: Measured, not guessed (0.14.0, 12 + 4 renders at the tile settings; the
#: 0.12.0 A/B study is the precedent and the warning -- twenty records were
#: nearly rewritten there when the harness was at fault).
#:
#: The first version was one sentence, "A plain photographic rendering.",
#: and it was too thin: the modifier clause became almost the whole prompt,
#: so the model rendered the modifier AS the subject. Colour grades flooded
#: the frame and lost the figure; Glossy Lacquer replaced the person with a
#: black lacquered mannequin head.
#:
#: Adding photographic anchoring fixed that, but a second draft that also
#: asserted "the person sharp", "plain even exposure" and "natural
#: perspective" over-corrected and **suppressed** the modifier -- Glossy
#: Lacquer came back as an ordinary untreated photograph, because the base
#: was now contradicting the axis.
#:
#: So: anchor the *scene and the framing*, and assert nothing about the
#: rendering itself. That is the axis's job. teal_orange scored best of the
#: three on both edge energy and tonal spread with this wording, and
#: glossy_lacquer regained its sheen without losing the person.
MODIFIER_BASE_STYLE = (
    "A straightforward photograph in an ordinary interior, the person "
    "filling the frame from the waist up."
)

#: The tile that says what all the others are a deviation from. Rendered
#: with the subject and base style and no modifier at all, shown at the
#: top of each axis section on the public reference page. Underscore
#: prefix so it can never collide with a modifier id.
BASELINE_ID = "_baseline"


# A handful of styles are about a technique or a design discipline rather
# than a look, and the category subject cannot show them. A concept-car
# render needs a car; an ambient occlusion pass needs geometry with
# crevices to occlude. The subject is part of the tile hash, so adding an
# entry here re-renders exactly that one tile.
STYLE_SUBJECT = {
    # Design disciplines: the subject IS the designed object.
    "automotive_design_concept": "a sleek concept car, three-quarter view",
    "furniture_design_render": "a moulded lounge chair, three-quarter view",
    "product_design_render": "a cordless electric kettle on a plain surface",
    "industrial_design_sketch": "a cordless power drill, three-quarter view",
    "packaging_label_design_mockup": "a cylindrical coffee tin with a label",
    "jewelry_design_board": "a pendant necklace and two rings",
    "sneaker_trainer_design": "a running shoe, three-quarter view",
    "watch_horology_face": "a wristwatch face seen straight on",
    # A magnification a person cannot be shown at. The category subject
    # put a torso in jeans on the tile, in high-contrast black and white.
    # The first override (pollen and fibres) was a technically perfect SEM
    # and a useless tile: an abstract texture field with no subject in it,
    # so there was nothing to compare against the other photography tiles.
    # A fly's head is the most recognisable SEM image there is.
    "scanning_electron_micrograph": "the head and compound eye of a housefly, "
                                    "seen at extreme magnification",
    # The stipple read correctly but the head was cropped away. Naming head
    # and shoulders explicitly is the fix the 0.12.0 A/B study measured.
    "coquille_board": "the head and shoulders of a fully clothed person, "
                      "looking straight at the camera",
    # Techniques that need geometry, motion or material to be visible.
    "ambient_occlusion_pass": "a cluster of stacked blocks and columns",
    "zbrush_sculpt_render": "a detailed creature bust on a turntable",
    "soft_body_dynamics": "a rubber ball squashing flat as it hits the ground",
    "rigid_body_dynamics": "a stone column shattering into tumbling fragments",
    "cloth_simulation": "a length of fabric draped over an invisible form",
    "fluid_simulation": "water splashing upward in a crown shape",
    "particle_hair_fur": "a shaggy long-haired animal",
    "displacement_mapping": "a stone wall with deep carved relief",
    "photogrammetry_scan": "a weathered stone statue scanned from all sides",
    # Not a hand: hands are the one subject image models reliably deform,
    # and a preview whose main feature is an extra finger teaches nothing
    # about the style.
    # Pure pattern systems. Against the category's standing figure the
    # model rendered a particle dissolve for Voronoi and an almost blank
    # sheet for Truchet - the pattern needs a surface to act on.
    "voronoi_cells": "a smooth ovoid sculpture, its whole surface divided "
                     "into irregular cells",
    "truchet_tiles": "a flat square decorative panel of repeating tiles",
    "subsurface_scattering": "a backlit marble bust and a translucent wax candle",
    "hdri_environment_lighting": "a chrome sphere and a matte sphere side by side",
    # Styles whose subject is a place, not a person. The category subject
    # puts a figure front and centre, which is the one thing each of these
    # is defined by not having. Worded affirmatively for the same reason
    # the data validator forbids negation in a positive prompt: "no
    # people" is the most reliable way to get people.
    # Design disciplines and typographic artefacts added in 0.9.0: the
    # category subject is a poster or a pictured motif, which a specimen
    # sheet and an instructional card both are not.
    # Five 0.9.0 tiles where the category subject produced a render that
    # did not show the style: a square frame cannot demonstrate a
    # letterboxed one, a flash portrait cropped to the legs, and the
    # pictured-motif subject drew a postcard rather than a carton.
    "anamorphic_widescreen": "a person standing at the left of a very wide "
                             "letterboxed frame with black bars across the "
                             "top and bottom",
    "press_flash": "the head and shoulders of a fully clothed person, "
                   "looking straight at the camera",
    "blaxploitation": "the head and shoulders of a fully clothed person, "
                      "looking straight at the camera",
    "milk_carton": "a gable-top milk carton seen straight on, a mountain and "
                   "a bird printed on its side panel",
    "yonkoma": "four square panels stacked in one vertical column, the same "
               "character drawn in each",
    "type_specimen": "the letter A shown very large above the same face "
                     "repeated at smaller sizes",
    "airline_safety_card": "a numbered row of instructional panels showing a "
                           "simplified seated figure",
    "sign_painting": "a hand-painted shop sign with bold lettering beside a "
                     "small painted motif",
    "illuminated_manuscript": "a decorated initial letter beside a small "
                              "figure on a vellum page",
    "studio_packshot": "a cordless electric kettle on a plain surface",
    "botanical_plate": "a flowering plant specimen with its leaves and a "
                       "cross-sectioned bloom",
    "wildlife_photography": "an alert wild deer standing in low light",
    # The category's "waist-up" subject rendered these headless (0.21.0).
    "orotone": "the head and shoulders of a fully clothed person, "
               "looking straight at the camera",
    "dye_transfer_print": "the head and shoulders of a fully clothed "
                          "person, looking straight at the camera",
    "three_color_separation": "the head and shoulders of a fully clothed "
                              "person, looking straight at the camera",
    "disposable_camera": "the head and shoulders of a fully clothed person, "
                         "looking straight at the camera",
    "webcam_frame": "the head and shoulders of a fully clothed person, "
                    "looking straight at the camera",
    "y2k_digicam": "the head and shoulders of a fully clothed person, "
                   "looking straight at the camera",
    "fisheye_lens": "the head and shoulders of a fully clothed person "
                    "standing close to the camera on a sunny city street",
    # A projection of the surroundings: a plain studio gives it nothing to curl.
    "tiny_planet_360": "a fully clothed person standing in an open town "
                       "square ringed by buildings and trees",
    "fluxus": "a partitioned box of small everyday objects and printed cards",
    "arte_povera": "a heap of burlap and rusted iron and untreated timber",
    "kinetic_art": "a construction of layered metal rods and discs on a plinth",
    "metaball": "three merging blobby spheres on a plain ground plane",
    "sdf_raymarch": "a repeating arrangement of geometric columns receding "
                    "into the distance",
    "liminal_space": "a deserted carpeted corridor lined with closed doors",
    "googie": "a roadside coffee shop with an upswept roof and a tall neon sign",
    "metaphysical_art": "a deserted arcaded town square with a distant tower",
    "vaporwave": "a marble bust on a checkerboard floor beside a potted palm",
    "land_art": "a vast spiral of heaped stone reaching out across a dry lake "
                "bed, seen from high above",
    "shan_shui": "a tall mountain rising above still water and drifting mist",
    # 0.13.0. Both are domestic-interior movements: the room is the
    # identity, not a setting the style happens to allow. The category
    # subject would put a person front and centre, which is the one thing
    # Vuillard's and Bonnard's interiors are not about.
    "nabis": "a cluttered domestic sitting room with patterned wallpaper, "
             "a table and a curtained window",
    "intimism": "a quiet domestic room with a table beside a softly lit "
                "window",
    # 0.10.0. Each of these is a layout, a diagram or a tradition with its
    # own canonical subject, and the category subject shows the subject
    # rather than the style.
    "isotype": "three rows of small repeated human pictograms above a "
               "printed caption",
    "solarpunk": "a tall building whose terraces and balconies are planted "
                 "with trees, seen from across the way",
    "pre_columbian_codex": "two figures in profile facing one another with "
                           "small glyph symbols set between them",
    "minhwa": "a tiger and a magpie beside a pine branch",
    "rosemaling": "a painted wooden panel with scrolling floral decoration "
                  "around a small central motif",
    # Second pass over the 0.10.0 tiles, after looking at a contact sheet.
    # Each of these rendered something true about the style and useless as
    # an advert for it: a poster hung on a gallery wall rather than filling
    # the frame, a whole scroll reduced to a hairline strip, a headless
    # suit, a figure too small to read, and a heat map where a texture
    # atlas belonged.
    "blacklight_poster": "a mountain and a flying bird filling the whole "
                         "picture area, edge to edge",
    "rubber_hose_animation": "a cheerful cartoon character standing and "
                             "waving, facing the camera, full figure",
    "upa_limited_animation": "one whole standing figure, head to feet, "
                             "centred with space around it",
    "emakimono": "two seated figures beside a low table, seen from above at "
                 "an oblique angle, filling the frame",
    "webcomic_infinite_canvas": "three loose comic panels stacked down the "
                                "page, the same character drawn in each, one "
                                "hand-lettered speech balloon above them",
    "uv_texture_layout": "the separated flat pieces of a character model - "
                         "head, torso, arms, legs - laid out side by side "
                         "across a chequered sheet",
    # 0.12.0. All three are printed or cut objects whose whole point is
    # their format, and the category subject shows the picture rather than
    # the artefact: memory records a poster style rendering as a poster
    # hung on a gallery wall. Each override says what should FILL the
    # frame, edge to edge.
    "film_one_sheet": "a tall printed sheet filling the whole frame edge to "
                      "edge, one person's head and shoulders large in the "
                      "upper half, big display lettering across the lower "
                      "half",
    # Retry after contact-sheet review: "slightly turned" plus "the spine
    # just visible" turned the book almost edge-on, so the tile showed a
    # spine rather than a jacket design.
    "book_jacket": "the front cover of a hardback book seen flat and "
                   "straight on, filling the whole frame edge to edge, one "
                   "bold landscape image across the middle and large title "
                   "lettering above it",
    "die_cut_vinyl_sticker": "one single sticker of a smiling cartoon cat "
                             "filling the whole frame, lying flat on a plain "
                             "pale surface",
    # 0.13.0. Only where the category subject would show the wrong thing.
    # The five craft_material additions get none: "a mountain and a flying
    # bird as the worked motif" is already exactly what a henna design, a
    # forged panel, a knotted pile, an ice carving and a slip-scratched pot
    # should each be rendering, and that is how every other craft tradition
    # in the pack is previewed.
    #
    # Camera behaviour needs something to move past.
    "drone_fpv_flythrough": "a low fast view rushing between tall rock "
                            "formations toward open sky",
    # A person pulled apart into components is not what this diagram is.
    "exploded_view_diagram": "a small mechanical device separated into its "
                             "component parts along straight axis lines",
    # The frame is a screen, which is exactly what `depicts` declares.
    "screenlife_desktop_film": "a computer screen filling the whole frame "
                               "edge to edge, several overlapping "
                               "application windows and one small video "
                               "call panel",
    # Gutai is material action on a surface, not a seated sitter.
    "gutai": "a broad expanse of thickly worked painted surface filling the "
             "whole frame",
    # Both painting additions are flat traditions the category's window and
    # tabletop would fight: one wants depth, the other has none.
    "tingatinga": "one large bird perched in a leafy tree, filling the whole "
                  "frame",
    "kalamkari": "a standing figure in flat frontal profile inside a wide "
                 "floral border",
    # A rendered figure is the one thing demoscene graphics are not.
    "demoscene": "a chrome bevelled logo above a starfield, colour bars "
                 "sweeping across the frame",
    # Printed and formed artefacts, same lesson as the 0.12.0 three above:
    # say what FILLS the frame, and say "flat and straight on", because
    # book_jacket's "slightly turned" put the tile edge-on.
    # Retry after contact-sheet review: naming the title first produced an
    # ornate heading over a blank cream page. Leading with the illustration,
    # and saying what is in it, fills the cover.
    "sheet_music_cover": "the front of a sheet music cover seen flat and "
                         "straight on, filling the whole frame edge to edge, "
                         "a large illustrated vignette of a mountain and a "
                         "bird across the middle with decorative title "
                         "lettering above it",
    "diner_menu": "a menu card seen flat and straight on, filling the whole "
                  "frame edge to edge, headings above columns of listed "
                  "items and prices",
    "tin_litho_toy": "a small pressed tin wind-up toy, three-quarter view, "
                     "filling the whole frame on a plain pale surface",
    # Retry after contact-sheet review: framing the disk produced a correct
    # disk carrying a completely blank label, which advertises nothing.
    "floppy_disk_label": "the printed paper label on a 3.5-inch floppy disk, "
                         "seen flat and straight on and filling the whole "
                         "frame edge to edge, a small logo and a title in "
                         "two flat spot colours above a ruled handwriting "
                         "strip",
    "midcentury_print_ad": "a full magazine advertisement page seen flat and "
                           "straight on, filling the whole frame edge to "
                           "edge, a headline above an illustration and two "
                           "columns of small text",
    # The subject is rendered AS a figure: a mountain-and-bird motif turned
    # into a statue or a toy shows the material but not the look people
    # pick these for. "Fully clothed" is load-bearing for the marble
    # statue: without it the classical prior renders a nude. A balloon dog
    # is the form the craft is known by.
    "funko_pop": "a single figure of a person, standing, front-facing, "
                 "centred",
    "lego_brick_build": "a single figure of a person, standing, "
                        "front-facing, centred",
    "muppets": "a single character, front-facing, waist-up, centred",
    "marble_statue": "a single standing figure of a fully clothed person, "
                     "front-facing, centred",
    "porcelain_figurine": "a single standing figure of a woman with "
                          "pinned-up hair in a long ruffled gown, "
                          "front-facing, centred",
    "carved_wood_figure": "a single standing figure of a fully clothed "
                          "person, front-facing, centred",
    "plush_toy": "a single figure of a person, seated, front-facing, centred",
    "balloon_twist_sculpture": "a small dog, standing, three-quarter view",
    # "A character" came back as Goku; a described person keeps their own look.
    "dragon_ball_toriyama": "a young woman with short hair in a jacket and "
                            "scarf, front-facing, centred, waist-up",
    # Character animation looks: the category's "rendered figure on a
    # ground plane" came back as a faceless mannequin.
    "pixar_3d_animation": "a fully clothed person standing, front-facing, "
                          "centred, waist-up",
    "arcane_fortiche": "a fully clothed person standing, front-facing, "
                       "centred, waist-up",
    # Heavy-grain, halftone and wash looks cropped the head off at waist-up.
    "spider_verse": "a fully clothed person standing, head and shoulders "
                    "fully in frame, front-facing, centred",
    "grindhouse": "a fully clothed person standing in a plain interior, "
                  "head and shoulders fully in frame, front-facing, centred",
    "super8_home_movie": "a fully clothed person standing in a plain "
                         "interior, head and shoulders fully in frame, "
                         "front-facing, centred",
    # 0.17.0. Each needs the subject the category default cannot show: a profile
    # tradition wants profile figures, a motion study wants motion, an
    # ornament tradition wants a panel to ornament.
    "chronophotography": "a fully clothed person walking in profile across the frame",
    "egyptian_tomb_painting": "two fully clothed figures in strict profile standing side by side, one larger than the other",
    "greek_black_figure": "two striding figures in profile, a band of repeating ornament above them",
    "paleolithic_cave_painting": "a herd of three large four-legged animals in mid-stride, drawn in profile",
    "tanjore_painting": "a serene seated figure framed by an ornate arch",
    "pakistani_truck_art": "a smiling portrait at the centre of a crowded ornamental panel",
    "fileteado_porteno": "a decorative scrollwork panel framing a small central flower",
    "pinstriping": "a symmetrical scroll flourish with a small centred emblem",
    # The category subject (a person seated by a window) rendered the
    # velvet tile headless; naming head and shoulders is the measured fix.
    "black_velvet_painting": "the head and shoulders of a fully clothed person, "
                             "looking straight at the camera",
    # Second pass after contact-sheet review: headless or cropped figures, or
    # a tile that showed the apparatus instead of the picture.
    "photochrom": "a wide view across a calm lake toward distant snow-capped mountains",
    "lith_print": "the head and shoulders of a fully clothed person, looking straight at the camera",
    "courtroom_sketch": "the head and shoulders of a fully clothed person, looking straight at the camera",
    "paint_by_number": "a bouquet of flowers in a vase",
    "pinscreen_animation": "the head and shoulders of a fully clothed person, looking straight at the camera",
    "paint_on_glass_animation": "the head and shoulders of a fully clothed person, looking straight at the camera",
    "sand_animation": "a swirling picture of a bird above rolling hills",
    "direct_on_film_animation": "the head and shoulders of a fully clothed person, looking straight at the camera",
    "neural_style_transfer": "a photograph of a harbour with moored boats",
    # 0.22.0. Processes that need their own kind of subject: a contact print
    # needs flat leaves, a three-exposure trick needs something moving, a
    # stress pattern needs clear plastic, a fish print needs the fish.
    "lumen_print": "fern fronds and leaves laid flat",
    "harris_shutter": "waves breaking on a rocky shore under drifting clouds",
    "photoelastic_stress": "a clear plastic fork, spoon and drinking cup",
    "gyotaku": "a whole sea bream fish seen from the side",
    "redscale_film": "the head and shoulders of a fully clothed person, "
                     "looking straight at the camera",
    "film_soup": "the head and shoulders of a fully clothed person, "
                 "looking straight at the camera",
    "kinescope_recording": "the head and shoulders of a fully clothed "
                           "person, looking straight at the camera",
    "telenovela": "the head and shoulders of a fully clothed person, "
                  "looking straight at the camera",
    # "A rendered figure" came back with a blank sphere for a head.
    "flash_web_cartoon": "a grinning cartoon character with big round eyes, "
                         "standing and waving, full figure",
    # Traditions the seated or facing figure pulled toward a neighbouring one:
    # each is shown with a subject its own painters used.
    "plains_ledger_art": "two horses running side by side, seen from the side",
    "mongol_zurag": "herders on horseback with grazing horses and camels beside "
                    "low round white yurts with domed roofs, open grassland",
    "rinpa_painting": "flowering irises beside a winding stream",
    "pompeian_wall_painting": "a woman in a long robe carrying a basket of "
                              "flowers, full figure",
    "macchiaioli": "a fully clothed person seated in sunlight beside a "
                   "table holding a vase of flowers, their face lit and "
                   "clearly visible",
    # 0.23.0, from a review of every older tile. "Waist-up" cropped the head off
    # in half the photographic and drawn styles; _PORTRAIT_STYLES below handles
    # those. These need a subject of their own: the style is a scale, a motion
    # or a tradition that a standing person cannot show.
    "aerial": "farm fields and a winding river seen from directly above",
    "food": "a bowl of noodle soup topped with fresh herbs on a wooden table",
    "macro": "a ladybird on a leaf covered in dew",
    "photomicrography": "a thin slice of plant stem, its cells magnified",
    "kirlian": "a single maple leaf",
    "schlieren": "a lit candle with warm air rising from the flame",
    "cymatics": "a square metal plate covered in fine white sand, seen from directly above",
    "high_speed": "a drop of milk splashing into a crown shape",
    "sports": "a sprinter in mid-stride on a running track",
    "infrared": "a country lane lined with tall leafy trees",
    "night": "a quiet city street with lit shop windows",
    "panoramic": "a mountain range across a wide valley",
    "tilt_shift": "a busy town square seen from high above",
    "luminogram_photogram": "a fern frond, a key and a pair of scissors laid flat",
    "chemigram": "flowing organic shapes and rings filling the whole sheet",
    "photo_booth_strip": "the same smiling fully clothed person in four "
                         "different poses, head and shoulders",
    "deep_focus": "a fully clothed person close to the camera and another in a "
                  "far doorway, both sharp",
    "day_for_night": "a rider on horseback crossing open grassland",
    "miniature_forced_perspective": "a harbour town with a lighthouse and "
                                    "moored ships",
    "split_screen": "a fully clothed person talking on a telephone in the left "
                    "half, another person on a telephone in the right half",
    "pov_first_person": "two hands gripping the handlebars of a bicycle on a "
                        "country road",
    "claymation": "a cheerful character with round eyes and a wide smile, "
                  "standing and waving, full figure",
    "calarts_tv_cartoon": "a cheerful character with a wide smile, standing "
                          "and waving, full figure",
    "still_life_drawing": "a jug, two apples and a folded cloth on a table",
    "marker_rendering": "a sleek concept car, three-quarter view",
    "tattoo_flash": "a swallow, a rose and an anchor",
    "corporate_memphis": "a fully clothed person sitting cross-legged with a "
                         "laptop",
    "sakuga_impact": "a fully clothed character throwing a punch toward the "
                     "viewer",
    "superflat": "a smiling cartoon character among smiling cartoon flowers",
    "kalighat": "a cat holding a fish in its mouth",
    "gongbi": "a songbird on a flowering branch",
    "reverse_glass": "a songbird among flowers",
    "purism": "a carafe, a drinking glass and a guitar on a table",
    "aboriginal_dot_painting": "winding trails linking round waterholes, seen "
                               "from directly above",
    "sand_painting": "a symmetrical design of a bird and four plants, seen "
                     "from directly above",
    "isometric_pixel": "a small cottage with a garden and a tree on a square "
                       "plot of ground",
    "ms_paint": "a smiling stick figure beside a house, a tree and a sun",
    "normal_pass": "a carved stone lion",
    "photoreal_3d": "a ripe pear and a brass teapot on a wooden table",
    "ray_traced_render": "a glass sphere and two polished metal spheres on a "
                         "chequered floor",
    "real_time_render_game_engine": "an armoured adventurer standing in a "
                                    "ruined stone courtyard",
    "3d_matte_painting": "a walled city on a cliff above a wide river valley",
    "needle_felted": "a small standing fox",
    "polymer_clay_sculpting": "a small bird perched on a leafy branch",
    "origami": "a crane with raised wings",
    "netsuke_carving": "a curled sleeping rabbit",
}

#: Styles the category's "waist-up" person rendered headless or cropped to the
#: legs. Naming the head and shoulders is the measured fix.
_PORTRAIT_STYLES = (
    "ai_generated_video", "airbrush", "ambrotype", "anaglyph_3d", "autochrome",
    "ballpoint_pen", "c_print", "carbon_print", "caricature", "charcoal",
    "chiaroscuro", "cibachrome", "colored_pencil", "cross_processed",
    "daguerreotype", "fincher", "found_footage", "french_new_wave",
    "gelatin_silver", "generative_ai_image", "giallo", "gouache", "graphite",
    "gum_bichromate", "handheld_shaky_cam", "hitchcockian", "lenticular_print",
    "lomography", "modern_digital_anime", "nineties_cel_anime", "oil_pastel",
    "pastel_drawing", "pixel_art", "platinum_palladium", "polaroid",
    "polaroid_transfer_emulsion_lift", "rotoscoping", "salt_print",
    "sanguine_red_chalk", "scribble_art", "showa_retro_anime",
    "sirkian_melodrama", "slit_scan", "smartphone_computational", "snorricam",
    "solarization", "stippling", "technicolor", "the_simpsons",
    "tintype_ferrotype", "urasawa_monster", "value_study", "watercolor",
    "wet_plate",
)
STYLE_SUBJECT.update(dict.fromkeys(
    _PORTRAIT_STYLES,
    "the head and shoulders of a fully clothed person, looking straight at "
    "the camera",
))

# Applied on top of each style's own negative, never instead of it. The
# old builder discarded the per-style negative entirely, which is why
# styles defined by what they exclude (ligne claire's "no hatching")
# rendered as their own opposite.
BASE_NEGATIVE = "nsfw, nude, text, watermark, signature, deformed, blurry"

# Deliberately NOT bumped when the modifier_tiles section was added:
# load_manifest() discards a manifest whose version it does not recognise,
# so a bump here would throw away every style tile hash and re-render the
# whole pack. The new section is additive and read with setdefault().
MANIFEST_VERSION = 2

#: Schema version of js/previews/index.json. 2 added a per-category "rev",
#: the content hash of that category's atlas, so the gallery can cache-bust
#: a stable filename. Every consumer treats a missing "rev" as "no suffix",
#: so an index written at version 1 still works. 3 added the three modifier
#: axes to the same `categories` map -- the map is keyed by the *picker
#: group*, and a modifier's group is its axis, so an axis atlas needs no
#: new lookup anywhere. Additive: a consumer reading version 3 finds three
#: extra keys it never asks for.
INDEX_VERSION = 3


# ---------------------------------------------------------------------------
# Hashing
# ---------------------------------------------------------------------------

def subject_for(category: str, style_id: str = "") -> str:
    """The subject to render this style against.

    A per-style override wins, then the category subject, then a generic
    fallback.
    """
    if style_id and style_id in STYLE_SUBJECT:
        return STYLE_SUBJECT[style_id]
    return CATEGORY_SUBJECT.get(category, FALLBACK_SUBJECT)


def _subject_for(style: dict) -> str:
    """The subject for a record, honouring a record-level override.

    Only the synthetic records built by ``modifier_record`` carry one; a
    real style record has no ``subject`` key and resolves exactly as it
    always has.
    """
    return style.get("subject", "") or subject_for(
        style.get("category", ""), style.get("id", "")
    )


def modifier_record(mid: str, rec: dict) -> dict:
    """A style-shaped record for one modifier, for the render pipeline.

    ``render_one``/``build_workflow``/``render_with_retry`` all take a
    style dict and never ask what kind of thing it is, so a modifier tile
    needs no second renderer -- only a record shaped like the thing those
    functions already accept. The id is namespaced with ``mod/`` so the
    source render lands in ``previews/src/mod/`` and cannot collide with a
    style id, and the prose is the neutral base style with the modifier's
    own clause after it, which is the order the node composes them in.
    """
    prose = (MODIFIER_BASE_STYLE + " " + rec.get("prose", "")).strip()
    return {
        "id": "mod/" + mid,
        "category": "",
        "subject": MODIFIER_SUBJECT,
        "prose": prose,
        "tags": rec.get("tags", ""),
        "negative": rec.get("negative", ""),
    }


def baseline_record() -> dict:
    """The no-modifier tile: same subject, same base style, nothing else."""
    return {
        "id": "mod/" + BASELINE_ID,
        "category": "",
        "subject": MODIFIER_SUBJECT,
        "prose": MODIFIER_BASE_STYLE,
        "tags": "",
        "negative": "",
    }


def tile_hash(style: dict, model: str) -> str:
    """Hash every input that affects how this tile looks."""
    payload = json.dumps(
        {
            "prose": style.get("prose", ""),
            "tags": style.get("tags", ""),
            "negative": style.get("negative", ""),
            "subject": _subject_for(style),
            "model": model,
            "render": RENDER,
            "tile": TILE_SIZE,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def load_manifest() -> dict:
    if not MANIFEST.is_file():
        return {"version": MANIFEST_VERSION, "model": "", "tiles": {}}
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except ValueError:
        return {"version": MANIFEST_VERSION, "model": "", "tiles": {}}
    if data.get("version") != MANIFEST_VERSION:
        return {"version": MANIFEST_VERSION, "model": "", "tiles": {}}
    return data


def save_manifest(manifest: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def atlas_rev(path: Path) -> str:
    """Short content hash of a packed atlas, used to cache-bust its URL.

    The atlas filenames are stable (``object_artifact.webp``), so a browser
    that has one cached will keep serving it while the *offsets* around it
    change -- and a repack that alters a category's grid shifts every cell
    index. The result is not a missing image but a visibly wrong one. The
    gallery appends this as ``?v=<rev>``, which changes the URL exactly when
    the pixels change and leaves it alone when they do not.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def stale_atlas_revs() -> list[str]:
    """Categories whose recorded ``rev`` disagrees with the atlas on disk.

    Catches "repacked and forgot to regenerate" in CI rather than in a
    user's browser. A category with no ``rev`` at all is an index written
    before this existed and is not an error -- the consumers fall back to
    the bare URL.
    """
    index_path = OUT_DIR / "index.json"
    if not index_path.is_file():
        return []
    try:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    bad = []
    for category, entry in sorted(raw.get("categories", {}).items()):
        recorded = entry.get("rev")
        if not recorded:
            continue
        atlas = OUT_DIR / entry.get("atlas", f"{category}.webp")
        if not atlas.is_file() or atlas_rev(atlas) != recorded:
            bad.append(category)
    return bad


def survey(model: str) -> tuple[list[str], list[str], list[str]]:
    """Return (missing, stale, orphan) style ids against the manifest.

    Two different questions get asked here, and only one of them can be
    answered on a fresh checkout:

    * Does the manifest know about this style, and does its hash still
      match the style text? That is the real gate. It catches the case
      this pipeline exists for: somebody edited a style and did not
      re-render its tile.
    * Is the full-size source render still on disk? That only matters on
      a machine that has rendered before, because ``previews/src`` is
      gitignored and never reaches a clone.

    Testing the second unconditionally made ``--check`` report all 433
    styles as missing on any fresh checkout, which is why CI had never
    once passed. When the source directory is absent entirely, the
    manifest is the only truth available and is trusted.
    """
    from data.styles import STYLES

    manifest = load_manifest()
    recorded = manifest.get("tiles", {})
    effective_model = model or manifest.get("model", "")
    have_sources = SRC_DIR.is_dir()

    missing, stale = [], []
    for sid, rec in STYLES.items():
        entry = recorded.get(sid)
        if entry is None:
            missing.append(sid)
        elif have_sources and not (SRC_DIR / f"{sid}.png").is_file():
            missing.append(sid)
        elif entry.get("hash") != tile_hash(rec, effective_model):
            stale.append(sid)

    orphan = [sid for sid in recorded if sid not in STYLES]
    return sorted(missing), sorted(stale), sorted(orphan)


# ---------------------------------------------------------------------------
# ComfyUI HTTP client
# ---------------------------------------------------------------------------

class ComfyClient:
    def __init__(self, url: str, front: bool = False):
        self.url = url.rstrip("/")
        #: Submit front-of-queue. Off by default: a build run should not
        #: quietly push in front of whatever the machine's owner already
        #: queued. On, it removes the need to hand-check GET /queue first.
        self.front = front

    def _get(self, path: str, timeout: int = 10) -> bytes:
        with urllib.request.urlopen(self.url + path, timeout=timeout) as response:
            return response.read()

    def reachable(self) -> bool:
        try:
            self._get("/system_stats", timeout=5)
            return True
        except (urllib.error.URLError, OSError):
            return False

    def unet_names(self) -> list[str]:
        try:
            info = json.loads(self._get("/object_info/UNETLoader"))
        except (urllib.error.URLError, OSError, ValueError):
            return []
        try:
            return list(info["UNETLoader"]["input"]["required"]["unet_name"][0])
        except (KeyError, IndexError, TypeError):
            return []

    def queue(self, workflow: dict) -> str | None:
        payload = {"prompt": workflow,
                   "client_id": "stylebook-preview-builder"}
        if self.front:
            # ComfyUI honours this on POST /prompt. It inserts ahead of
            # PENDING work; it never deletes or reorders anything already
            # running, and nothing already queued is removed.
            payload["front"] = True
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.url + "/prompt", data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read()).get("prompt_id")
        except urllib.error.HTTPError as error:
            print(f"    queue rejected: {error.read()[:300].decode('utf-8', 'replace')}")
        except (urllib.error.URLError, OSError, ValueError) as error:
            print(f"    queue failed: {error}")
        return None

    def wait(self, prompt_id: str, timeout: int = 600) -> dict | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                history = json.loads(self._get(f"/history/{prompt_id}", timeout=10))
                entry = history.get(prompt_id)
                if entry is not None:
                    return entry
            except (urllib.error.URLError, OSError, ValueError):
                pass
            time.sleep(2)
        return None

    def image(self, filename: str, subfolder: str = "") -> bytes | None:
        query = urllib.parse.urlencode(
            {"filename": filename, "subfolder": subfolder, "type": "output"}
        )
        try:
            return self._get(f"/view?{query}", timeout=60)
        except (urllib.error.URLError, OSError) as error:
            print(f"    fetch failed for {filename}: {error}")
            return None


def modifier_targets() -> list[tuple[str, dict]]:
    """Every modifier, plus the baseline, in axis order.

    All six axes since 0.15.0. The baseline is what every tile on an axis
    is a deviation from, so it is packed into each axis atlas -- see
    ARCHITECTURE.md for why ``era`` and ``mood`` are closed to new
    records even though they are no longer closed to pictures.
    """
    from data.modifiers import MODIFIERS, MODIFIERS_BY_AXIS

    out: list[tuple[str, dict]] = [(BASELINE_ID, baseline_record())]
    for axis in PREVIEW_AXES:
        for mid in MODIFIERS_BY_AXIS.get(axis, []):
            if mid in MODIFIERS:
                out.append((mid, modifier_record(mid, MODIFIERS[mid])))
    return out


def survey_modifiers(model: str) -> tuple[list[str], list[str], list[str]]:
    """(missing, stale, orphan) modifier tile ids against the manifest.

    Same two questions, and the same fresh-checkout caveat, as survey():
    the manifest is tracked and previews/src is not, so the source render
    is only asked about on a machine that has rendered before.
    """
    manifest = load_manifest()
    recorded = manifest.get("modifier_tiles", {})
    effective_model = model or manifest.get("model", "")
    have_sources = MOD_SRC_DIR.is_dir()

    missing, stale = [], []
    wanted = dict(modifier_targets())
    for mid, record in wanted.items():
        entry = recorded.get(mid)
        if entry is None:
            missing.append(mid)
        elif have_sources and not (MOD_SRC_DIR / f"{mid}.png").is_file():
            missing.append(mid)
        elif entry.get("hash") != tile_hash(record, effective_model):
            stale.append(mid)
    orphan = sorted(set(recorded) - set(wanted))
    return sorted(missing), sorted(stale), orphan


def build_workflow(positive: str, negative: str, model: str,
                   style_id: str = "preview") -> dict:
    """A Chroma text-to-image graph, matching the node's own prose output."""
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": model, "weight_dtype": "default"}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "3": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "t5xxl_fp16.safetensors",
                         "type": "chroma", "device": "default"}},
        "4": {"class_type": "T5TokenizerOptions",
              "inputs": {"min_padding": 0, "min_length": 0, "clip": ["3", 0]}},
        "5": {"class_type": "ModelSamplingAuraFlow",
              "inputs": {"shift": 1, "model": ["1", 0]}},
        "6": {"class_type": "CLIPTextEncode",
              "inputs": {"text": positive, "clip": ["4", 0]}},
        "7": {"class_type": "CLIPTextEncode",
              "inputs": {"text": negative, "clip": ["4", 0]}},
        "8": {"class_type": "CFGGuider",
              "inputs": {"cfg": RENDER["cfg"], "model": ["5", 0],
                         "positive": ["6", 0], "negative": ["7", 0]}},
        "9": {"class_type": "KSamplerSelect",
              "inputs": {"sampler_name": RENDER["sampler"]}},
        "10": {"class_type": "BasicScheduler",
               "inputs": {"scheduler": RENDER["scheduler"],
                          "steps": RENDER["steps"], "denoise": 1,
                          "model": ["5", 0]}},
        "11": {"class_type": "RandomNoise",
               "inputs": {"noise_seed": RENDER["seed"]}},
        "12": {"class_type": "EmptySD3LatentImage",
               "inputs": {"width": RENDER["width"],
                          "height": RENDER["height"], "batch_size": 1}},
        "13": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["11", 0], "guider": ["8", 0],
                          "sampler": ["9", 0], "sigmas": ["10", 0],
                          "latent_image": ["12", 0]}},
        "14": {"class_type": "VAEDecode",
               "inputs": {"samples": ["13", 0], "vae": ["2", 0]}},
        # Name the file after the style. The old prefix produced
        # stylebook_preview_00119_.png, which cannot be traced back to a
        # style without counting render order.
        "15": {"class_type": "SaveImage",
               "inputs": {"filename_prefix": f"stylebook/{style_id}",
                          "images": ["14", 0]}},
    }


def render_one(client: ComfyClient, style: dict, model: str) -> bool:
    """Render one style's preview into previews/src. Returns success."""
    subject = _subject_for(style)
    # Match the node's own prose output: subject first, style as a
    # trailing rendering clause. A tile that does not represent what the
    # node emits is worse than no tile.
    positive = f"{subject}. {style.get('prose', '')}".strip()
    negative = ", ".join(
        part for part in (style.get("negative", ""), BASE_NEGATIVE) if part
    )

    prompt_id = client.queue(
        build_workflow(positive, negative, model, style["id"])
    )
    if not prompt_id:
        return False
    history = client.wait(prompt_id)
    if not history:
        print("    timed out waiting for the render")
        return False

    for output in history.get("outputs", {}).values():
        for image in output.get("images", []):
            data = client.image(image.get("filename", ""), image.get("subfolder", ""))
            if data:
                # parents=True matters: a modifier's id is "mod/<id>", so
                # the destination is one directory deeper than a style's.
                target = SRC_DIR / f"{style['id']}.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                (target).write_bytes(data)
                return True
    print("    render produced no image")
    return False


def prune_sources(styles: dict) -> int:
    """Delete source renders for styles the pack no longer ships.

    ``previews/src`` is gitignored and rebuildable, so a renamed style
    leaves its old PNG behind where git will never mention it. Thirty-six
    of them, about 50 MB, had piled up by 0.10.0 from renames like
    studio_ghibli -> ghibli_studio. Harmless, but they are also exactly
    why ``ls previews/src | wc -l`` is not a completeness check -- the
    count agreed with the style count while eighteen tiles were missing.
    """
    # The manifest entry goes too: nothing else ever removes one, so a
    # dropped style stayed an "orphan tile" in every --check forever.
    manifest = load_manifest()
    gone = [sid for sid in manifest["tiles"] if sid not in styles]
    if gone:
        for sid in gone:
            del manifest["tiles"][sid]
        save_manifest(manifest)
        print(f"Dropped {len(gone)} manifest entr{'y' if len(gone) == 1 else 'ies'} "
              f"for removed styles: {', '.join(sorted(gone))}")
    if not SRC_DIR.is_dir():
        print("No previews/src directory; nothing to prune.")
        return 0
    orphans = sorted(
        path for path in SRC_DIR.glob("*.png") if path.stem not in styles
    )
    if not orphans:
        print("previews/src holds no renders of removed styles.")
        return 0
    freed = sum(path.stat().st_size for path in orphans)
    for path in orphans:
        print(f"  removing {path.name}")
        path.unlink()
    print(f"Pruned {len(orphans)} render(s), freeing {freed / 1_048_576:.1f} MB.")
    return 0


#: How many times to re-attempt one tile before giving up on it.
#: A full run is several hundred renders over a couple of hours, and a
#: single transient failure -- ComfyUI busy, a socket dropped, a VRAM
#: hiccup -- used to leave a permanent gap that only a later `--check`
#: revealed and only a manual `--style` re-run filled.
RENDER_ATTEMPTS = 3


def render_with_retry(client: ComfyClient, style: dict, model: str) -> bool:
    """render_one, with a short backoff between attempts."""
    for attempt in range(1, RENDER_ATTEMPTS + 1):
        if render_one(client, style, model):
            return True
        if attempt < RENDER_ATTEMPTS:
            delay = 5 * attempt
            print(f"    attempt {attempt} failed; retrying in {delay}s")
            time.sleep(delay)
    return False


# ---------------------------------------------------------------------------
# Atlas packing
# ---------------------------------------------------------------------------

def pack_atlases() -> int:
    """Pack per-category sprite sheets and write the gallery index.

    This is the step the old script documented but never implemented, so
    the committed atlases could not be reproduced from the repository.
    """
    try:
        from PIL import Image
    except ImportError:
        print("Packing needs Pillow. Install it with: pip install Pillow")
        print("(Pillow is a build-time tool only. The node pack itself "
              "still has no runtime dependencies.)")
        return 1

    import math

    from data.styles import CATEGORIES, STYLES

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    index = {
        # Bumped to 2 when per-category "rev" was added. A consumer reading
        # an older index simply finds no "rev" and falls back to the bare
        # atlas URL, so this is informational rather than a gate.
        "version": INDEX_VERSION,
        "model": load_manifest().get("model", ""),
        "tile": TILE_SIZE,
        "categories": {},
    }

    from data.modifiers import MODIFIERS_BY_AXIS

    # (group key, ordered ids, source directory). The index is keyed by
    # the *picker group*, and a modifier's group is its axis, so the three
    # axis atlases drop into the same map the 12 style categories use and
    # every consumer -- gallery, public pages, generate_js_data -- reads
    # them with the code it already has. The baseline is packed into each
    # axis atlas because it is what every tile on that axis is a deviation
    # from, and it costs one 256px cell.
    groups: list[tuple[str, list[str], Path]] = [
        (category,
         sorted(sid for sid, rec in STYLES.items()
                if rec.get("category") == category),
         SRC_DIR)
        for category in CATEGORIES
    ]
    groups.extend(
        (axis, [BASELINE_ID] + list(MODIFIERS_BY_AXIS.get(axis, [])), MOD_SRC_DIR)
        for axis in PREVIEW_AXES
    )

    for category, ids, src_dir in groups:
        present = [sid for sid in ids if (src_dir / f"{sid}.png").is_file()]
        if not present:
            print(f"  {category}: no source renders, skipped")
            continue

        columns = math.ceil(math.sqrt(len(present)))
        rows = math.ceil(len(present) / columns)
        sheet = Image.new(
            "RGB", (columns * TILE_SIZE, rows * TILE_SIZE), (18, 18, 18)
        )

        tiles = {}
        for position, sid in enumerate(present):
            column, row = position % columns, position // columns
            with Image.open(src_dir / f"{sid}.png") as source:
                thumb = source.convert("RGB").resize(
                    (TILE_SIZE, TILE_SIZE), Image.LANCZOS
                )
            sheet.paste(thumb, (column * TILE_SIZE, row * TILE_SIZE))
            tiles[sid] = {"x": column * TILE_SIZE, "y": row * TILE_SIZE,
                          "w": TILE_SIZE, "h": TILE_SIZE}

        atlas_name = f"{category}.webp"
        sheet.save(OUT_DIR / atlas_name, "WEBP", quality=82, method=6)
        index["categories"][category] = {
            "atlas": atlas_name,
            "rev": atlas_rev(OUT_DIR / atlas_name),
            "tiles": tiles,
        }
        size_kb = (OUT_DIR / atlas_name).stat().st_size // 1024
        print(f"  {category}: {len(present)} tiles, "
              f"{columns}x{rows}, {size_kb} KB")

    (OUT_DIR / "index.json").write_text(
        json.dumps(index, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8", newline="\n",
    )
    print(f"\nWrote {OUT_DIR / 'index.json'}")
    print("Now run: python scripts/generate_js_data.py")
    return 0



# ---------------------------------------------------------------------------
# Review sheets
# ---------------------------------------------------------------------------

def build_contact_sheets(only: str | None = None) -> int:
    """Write labelled review sheets to previews/review.

    Reviewing 433 thumbnails one file at a time is impractical for a
    person and expensive for a model. One labelled sheet per category
    puts every tile in that category side by side with its style id
    underneath, so a wrong or ugly render is obvious at a glance and the
    id needed to redo it is right there:

        python scripts/build_previews.py --style <id>
    """
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("Review sheets need Pillow. Install it with: pip install Pillow")
        return 1

    import math

    from data.styles import CATEGORIES, STYLES

    from data.modifiers import MODIFIERS_BY_AXIS

    review_dir = ROOT / "previews" / "review"
    review_dir.mkdir(parents=True, exist_ok=True)

    cell, label_h, pad = 220, 26, 6
    # Same (group, ids, source dir) shape as pack_atlases, and for the same
    # reason: a modifier tile that misrepresents what the node emits is
    # exactly as bad as a style tile that does, so it gets reviewed the
    # same way. The baseline leads each axis sheet, because "is this tile
    # wrong" is unanswerable without the thing it deviates from.
    sheets: list[tuple[str, list[str], Path]] = [
        (category,
         sorted(sid for sid, rec in STYLES.items()
                if rec.get("category") == category),
         SRC_DIR)
        for category in CATEGORIES
    ]
    sheets.extend(
        (axis, [BASELINE_ID] + list(MODIFIERS_BY_AXIS.get(axis, [])), MOD_SRC_DIR)
        for axis in PREVIEW_AXES
    )
    if only:
        sheets = [g for g in sheets if g[0] == only]
    written = 0

    for category, ids, src_dir in sheets:
        present = [sid for sid in ids if (src_dir / f"{sid}.png").is_file()]
        if not present:
            print(f"  {category}: no renders yet, skipped")
            continue

        columns = min(6, len(present))
        rows = math.ceil(len(present) / columns)
        sheet = Image.new(
            "RGB",
            (columns * (cell + pad) + pad, rows * (cell + label_h + pad) + pad),
            (24, 24, 24),
        )
        draw = ImageDraw.Draw(sheet)

        for position, sid in enumerate(present):
            column, row = position % columns, position // columns
            x = pad + column * (cell + pad)
            y = pad + row * (cell + label_h + pad)
            with Image.open(src_dir / f"{sid}.png") as source:
                sheet.paste(source.convert("RGB").resize((cell, cell),
                                                         Image.LANCZOS), (x, y))
            # The id, not the label: it is what --style takes.
            text = sid if len(sid) <= 30 else sid[:29] + "~"
            draw.text((x + 2, y + cell + 6), text, fill=(200, 200, 200))

        out = review_dir / f"{category}.jpg"
        sheet.save(out, "JPEG", quality=76, optimize=True)
        size_kb = out.stat().st_size // 1024
        print(f"  {category}: {len(present)} tiles -> {out.name} ({size_kb} KB)")
        written += 1

    print(f"\nWrote {written} review sheet(s) to previews/review")
    print("Redo any single tile with: "
          "python scripts/build_previews.py --style <id>")
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def resolve_model(client: ComfyClient, requested: str) -> str | None:
    """Resolve ``--model`` against the instance's checkpoints.

    Rendering guesses nothing. An exact filename wins; a substring must
    match exactly one checkpoint or the run is refused with the full
    list. There is deliberately no fallback pick: this script once chose
    between base model and Turbo merge on its own and rendered hours of
    plausible-looking, wrong tiles before anyone noticed.
    """
    names = client.unet_names()
    if requested in names:
        return requested
    matches = [n for n in names if requested.lower() in n.lower()]
    if len(matches) == 1:
        return matches[0]
    if requested:
        print(f"Model {requested!r} matched {len(matches)} checkpoints. "
              "Pass enough of the name to match exactly one:")
        candidates = matches or names
    else:
        print("--model is required to render: refusing to guess a "
              "checkpoint. Pass one of:")
        candidates = names
    for n in candidates[:25]:
        print(f"  {n}")
    if len(candidates) > 25:
        print(f"  ... and {len(candidates) - 25} more")
    return None


def render_modifier_targets(client: "ComfyClient", model: str,
                            scope: list[str]) -> int:
    """Render the stale/missing modifier tiles. Returns the failure count.

    The manifest section is separate from the styles' (``modifier_tiles``
    rather than ``tiles``) so a modifier id can never shadow a style id,
    and it is saved after every render for the same reason the style loop
    does it: a multi-hour unattended run must survive being stopped.
    """
    targets = dict(modifier_targets())
    if scope:
        unknown = [m for m in scope if m not in targets]
        if unknown:
            print(f"Unknown modifier id(s): {unknown}")
            return len(unknown)
        wanted = sorted(scope)
    else:
        missing, stale, _ = survey_modifiers(model)
        wanted = sorted(set(missing) | set(stale))

    if not wanted:
        print("Nothing to render; every modifier tile is current.")
        return 0

    manifest = load_manifest()
    manifest["model"] = model
    tiles = manifest.setdefault("modifier_tiles", {})
    done = failed = 0
    for position, mid in enumerate(wanted, 1):
        record = targets[mid]
        print(f"[{position}/{len(wanted)}] modifier {mid}")
        if render_with_retry(client, record, model):
            tiles[mid] = {"hash": tile_hash(record, model)}
            done += 1
        else:
            failed += 1
        save_manifest(manifest)
    print(f"\nRendered {done} modifier tiles, failed {failed}.")
    return failed


def verify_after_build(model: str, scope: list[str] | None,
                       only: str | None,
                       check_modifiers: bool = False,
                       modifier_scope: list[str] | None = None) -> int:
    """Re-survey after packing, and fail loudly if anything is still stale.

    A build run that exits 0 must *mean* "every artefact this run was
    responsible for is current", not "the code ran to the end". One full
    run rendered 29 tiles, exited 0, and still needed a manual ``--pack``;
    the cause was never established, so the claim is made self-verifying
    instead of chased. ``scope`` narrows the check to the ids the run was
    asked to render (``--style``); ``only`` narrows it to one category.
    """
    from data.styles import STYLES

    missing, stale, _ = survey(model)
    if scope:
        wanted = set(scope)
        missing = [s for s in missing if s in wanted]
        stale = [s for s in stale if s in wanted]
    elif only:
        missing = [s for s in missing
                   if STYLES.get(s, {}).get("category") == only]
        stale = [s for s in stale
                 if STYLES.get(s, {}).get("category") == only]
    mod_missing, mod_stale = [], []
    if check_modifiers:
        mod_missing, mod_stale, _ = survey_modifiers(model)
        if modifier_scope:
            wanted = set(modifier_scope)
            mod_missing = [m for m in mod_missing if m in wanted]
            mod_stale = [m for m in mod_stale if m in wanted]
    bad_revs = stale_atlas_revs()
    if not (missing or stale or mod_missing or mod_stale or bad_revs):
        print("Verified: every artefact this run was responsible for is current.")
        return 0
    print("\nBuild finished but its artefacts are NOT current:")
    for label, ids in (("missing tile", missing), ("stale tile", stale),
                       ("missing modifier tile", mod_missing),
                       ("stale modifier tile", mod_stale),
                       ("stale atlas rev", bad_revs)):
        for item in ids:
            print(f"    {label}: {item}")
    print("\nRe-run the build, or python scripts/build_previews.py --pack")
    return 1


def main() -> int:
    # A multi-hour unattended run writes into a pipe, where the default
    # block buffering hides all of its progress until it exits -- which is
    # how one run produced completely empty captured stdout.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):  # pragma: no cover - odd stdout
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="Report stale/missing tiles and exit non-zero.")
    parser.add_argument("--build", action="store_true",
                        help="Render stale and missing tiles.")
    parser.add_argument("--pack", action="store_true",
                        help="Repack atlases from previews/src.")
    parser.add_argument("--all", action="store_true",
                        help="With --build, re-render every style.")
    parser.add_argument("--only", metavar="CATEGORY",
                        help="Restrict to one category.")
    parser.add_argument("--style", metavar="ID", action="append", default=[],
                        help="Render just this style id. Repeatable. "
                             "Use when one tile came out wrong.")
    parser.add_argument("--modifiers", action="store_true",
                        help="With --build, render the modifier tiles "
                             "(all six axes) as well as "
                             "the styles.")
    parser.add_argument("--modifier", metavar="ID", action="append", default=[],
                        help="Render just this modifier id. Repeatable. "
                             "Mirrors --style; use when one tile came out "
                             "wrong. '_baseline' is the no-modifier tile.")
    parser.add_argument("--prune", action="store_true",
                        help="Delete source renders for styles the pack no "
                             "longer ships. previews/src is gitignored, so "
                             "these are invisible to git and accumulate.")
    parser.add_argument("--contact-sheet", action="store_true",
                        help="Write labelled review sheets to previews/review.")
    parser.add_argument("--url", default=DEFAULT_URL,
                        help=f"ComfyUI address (default {DEFAULT_URL}).")
    parser.add_argument("--model", default="",
                        help="UNet filename or unique substring of one. "
                             "Required whenever rendering (--build/--style).")
    parser.add_argument("--front", action="store_true",
                        help="Submit each job front-of-queue. Off by "
                             "default, because a build run should not push "
                             "in front of work the machine's owner already "
                             "queued. Inserts ahead of pending jobs only; "
                             "nothing queued is deleted or reordered.")
    args = parser.parse_args()

    if not (args.check or args.build or args.pack or args.contact_sheet
            or args.prune):
        args.check = True
    if args.style or args.modifier:
        args.build = True
        args.check = False
    if args.modifier:
        args.modifiers = True

    from data.styles import STYLES

    if args.prune:
        return prune_sources(STYLES)

    if args.check:
        missing, stale, orphan = survey(args.model)
        if args.only:
            keep = lambda ids: [  # noqa: E731
                s for s in ids if STYLES.get(s, {}).get("category") == args.only
            ]
            missing, stale = keep(missing), keep(stale)
        print(f"Styles: {len(STYLES)}")
        print(f"  missing tiles: {len(missing)}")
        print(f"  stale tiles:   {len(stale)}")
        print(f"  orphan tiles:  {len(orphan)}")
        for label, ids in (("missing", missing), ("stale", stale)):
            for sid in ids[:15]:
                print(f"    {label}: {sid}")
            if len(ids) > 15:
                print(f"    ... and {len(ids) - 15} more {label}")
        # Modifier tiles are checked unconditionally, exactly like style
        # tiles: CI has to catch "edited a modifier and did not re-render"
        # the same way it catches it for a style. --only names a style
        # category, so it silences this section rather than filtering it.
        mod_missing, mod_stale, mod_orphan = ([], [], [])
        if not args.only:
            mod_missing, mod_stale, mod_orphan = survey_modifiers(args.model)
            print(f"Modifier tiles ({', '.join(PREVIEW_AXES)}, plus baseline):")
            print(f"  missing tiles: {len(mod_missing)}")
            print(f"  stale tiles:   {len(mod_stale)}")
            print(f"  orphan tiles:  {len(mod_orphan)}")
            for label, ids in (("missing", mod_missing), ("stale", mod_stale)):
                for mid in ids[:15]:
                    print(f"    {label}: {mid}")
                if len(ids) > 15:
                    print(f"    ... and {len(ids) - 15} more {label}")
        if missing or stale:
            print("\nRun: python scripts/build_previews.py --build")
            return 1
        if mod_missing or mod_stale:
            print("\nRun: python scripts/build_previews.py "
                  "--build --modifiers")
            return 1
        bad_revs = stale_atlas_revs()
        if bad_revs:
            print(f"  atlas rev mismatch: {len(bad_revs)}")
            for category in bad_revs:
                print(f"    rev: {category}")
            print("\nThe index.json 'rev' no longer matches the atlas bytes, "
                  "so the gallery would cache-bust to the wrong URL.")
            print("Run: python scripts/build_previews.py --pack")
            return 1
        print("\nAll preview tiles are current.")
        return 0

    if args.contact_sheet and not args.build:
        return build_contact_sheets(args.only)

    if args.build:
        client = ComfyClient(args.url, front=args.front)
        if not client.reachable():
            print(f"No ComfyUI at {args.url}. Start it, or pass --url.")
            return 1
        model = resolve_model(client, args.model)
        if not model:
            return 1
        print(f"Rendering against {model} at {args.url}\n")

        if args.style:
            unknown = [s for s in args.style if s not in STYLES]
            if unknown:
                print(f"Unknown style id(s): {unknown}")
                return 1
            targets = sorted(args.style)
        elif args.modifier:
            # --modifier <id> means "redo this one bad tile", mirroring
            # --style <id>. Without this it would also sweep up every
            # stale style tile, which is emphatically not what was asked.
            targets = []
        elif args.all:
            targets = sorted(STYLES)
        else:
            missing, stale, _ = survey(model)
            targets = sorted(set(missing) | set(stale))
        if args.only:
            targets = [s for s in targets
                       if STYLES.get(s, {}).get("category") == args.only]

        if not targets:
            if not args.modifier:
                print("Nothing to render; every style tile is current.")
        else:
            manifest = load_manifest()
            manifest["model"] = model
            tiles = manifest.setdefault("tiles", {})
            done = failed = 0
            for position, sid in enumerate(targets, 1):
                style = STYLES[sid]
                print(f"[{position}/{len(targets)}] {sid} ({style['category']})")
                if render_with_retry(client, style, model):
                    tiles[sid] = {"hash": tile_hash(style, model)}
                    done += 1
                else:
                    failed += 1
                # Save as we go: a long unattended run must survive a stop.
                save_manifest(manifest)
            print(f"\nRendered {done}, failed {failed}.")
            if failed:
                return 1
        if args.modifiers:
            failed = render_modifier_targets(client, model, args.modifier)
            if failed:
                return 1

        result = pack_atlases()
        if args.contact_sheet:
            build_contact_sheets(args.only)
        if result:
            return result
        return verify_after_build(model, args.style, args.only,
                                  check_modifiers=args.modifiers,
                                  modifier_scope=args.modifier)

    return pack_atlases()


if __name__ == "__main__":
    sys.exit(main())
