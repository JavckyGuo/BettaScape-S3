# Deskworlds reference renderer

Source: https://github.com/chaseleantj/deskworlds/tree/6c0676c400026191ac5aa0d95ca3976239c7658c

The JavaScript files are from `scenes/bettascape/src/` and the two
Three.js files are from `vendor/` at the revision above. The Deskworlds
license is included in LICENSE. Three.js identifies its MIT license
in the source headers.

The reference runner applies the Betta Glow reef color grading and
render settings at serve time. The vendored files remain unchanged.

`capture.js` runs the pinned vertex shaders with WebGL2 transform feedback
and optionally renders the original fragment shaders into a UV atlas.
The capture runner exports per-frame geometry and atlas PNGs for Blender.
Atlas colors include the reference camera's shader lighting. See
`verification/README.md` for the capture and render commands.
