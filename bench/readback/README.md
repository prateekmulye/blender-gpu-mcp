# Independent reading of the editable worlds proof

The builder's own test reads its own files. These scripts were written separately, use plain Blender with no add-on, and compare two saved files in full.

    blender -b --factory-startup --disable-autoexec -P read_scene.py -- a.blend a.json
    python3 compare.py a.json b.json

Build 2151eae (draft PR 106), 2026-12-23, Linux, Blender 5.3.0:

- Of the 14 proof files, "undone" matches "railing" and "redone" matches "moved" in both scenes.
- `hand_edits.py` makes a second, different set of hand edits on the moor scene. Moving the stream, doubling the trees and widening the bridge kept them all except one.
- The one that broke: a shape key on the bridge frame. The deck became wider, the frame you see did not, and nothing said so.
- Undo was not exact near a sculpted bump: 288 ground points changed color, 2 trees moved up to 0.16 m and 311 grass clumps up to 1.05 m. The sculpting itself stayed.
- In the valley, about 267 of 649 rocks kept their place when the bank moved. In the moor, 615 of 624 did.

Build b4c43f4 (same draft PR), same day, moor scene only, same hand edits:

- The bridge frame's shape key now follows the wider deck, and the plan says so.
- Undo brings back everything `read_scene.py` compares, except the ground's hidden `mine_z` attribute (408 points, up to 1.10 m). The visible ground is identical. Redo is exact.
- The plan for the change does not say that stones and tussocks follow the stream. The undo and redo plans do.

The hand edits are a script standing in for a person. No artist has tried this.
