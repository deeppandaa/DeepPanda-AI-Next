# Godot decision note

- Domain: open-source, cross-platform 2D/3D engine with an editor and scene/node model; engine implementation is primarily C++ while games can use GDScript or C#.
- Decision fit: strong candidate when scene editing, integrated asset/import/export tools, and one editor for 2D/3D are more important than adopting a Java or browser-only framework.
- Architecture evidence: root `README.md` identifies the engine, supported platforms, and MIT license; `scene/main/node.h` and `scene/main/scene_tree.h` expose core scene graph/lifecycle APIs; `tests/scene/test_node_2d.cpp` is a native scene test.
- Decision boundary: distinguish engine source code (C++) from the scripting language used by a game. Reading the whole engine is not a prerequisite for building a game; start with a small project and its scenes/scripts.
- Verification scope: README and selected source/test paths inspected statically; no C++ build or game execution.
- Provenance: `%USERPROFILE%\Downloads\godot-master.zip`; SHA-256 `f533b6856f354ab1493c3fcd011bf4724f582e6ffef7b25ea230a112562423cc`; archive root `godot-master/`; reviewed 2026-10-05.
