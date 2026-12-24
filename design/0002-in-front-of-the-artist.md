# 0002: Every edit in front of the artist

Status: proposed (24 Dec 2026). Scope: server, bridge add-on.

## The problem

The assistant worked in a Blender without a window. The artist saw pictures afterwards, and an artist who
worked in the same file at the same time could lose work. Tools that let a model watch a screen solve this by
sending it pictures all the time, which costs far more than it tells: a picture does not say that a lamp moved by 3 cm.

## Decision

1. **The window is the default.** The server starts Blender with a window and the standing connection it already
   had (a loopback socket). Edits are still direct operations on Blender's data, never mouse movements.
2. **The assistant reads data, not pixels.** Blender reports which data changed outside a request. The add-on
   compares it with what the assistant last saw and adds the difference, in words, to the next reply. Nothing is
   sent while nothing happens.
3. **The artist's work wins.** A request that names something changed unseen is refused once. Requests wait for a
   running gesture. Work done by hand becomes a step of its own in the journal (`by_hand`) and is saved before the
   assistant's next change, so undo can tell the two apart.
4. **The window belongs to the workspace.** It outlives the server. The next server finds it through
   `.bgmcp/open.json`, checks that it holds the scene of the last save (`mark` in `state.json`) and goes on in it.
5. **The view must not cost the work anything.** Reads do not wait for a drawing. The requests of one call are
   answered together. A scene that is slow to draw is drawn less often, and with simple shading.

## What we did not do

- Render in a second, hidden Blender so that the window never stands still. It needs the scene copied for each
  render. Worth doing next.
- Merge two edits to the same object. The assistant is told and decides again.
