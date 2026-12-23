"""Bevel Bridge: a local, token-locked bridge between Blender and the Bevel MCP server.

Live mode (this add-on): open the N panel > Bevel, pick a workspace folder,
press Start. The bridge listens on 127.0.0.1 only and accepts a client only
if it presents the token stored in the Bevel token file (created by
`bevel token`). Requests run on Blender's main thread through a timer.

Headless mode needs no add-on: Bevel starts Blender in the background with
headless.py.
"""

VERSION = "0.1.0"

bl_info = {
    "name": "Bevel Bridge",
    "author": "Zibbleworks and contributors",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Bevel",
    "description": "Local, token-locked bridge for the Bevel Blender MCP server",
    "category": "Import-Export",
}

try:
    import bpy  # noqa: F401
except ImportError:  # imported outside Blender (tests, packaging)
    bpy = None

if bpy is not None:
    from . import live

    def register():
        live.register()

    def unregister():
        live.unregister()
