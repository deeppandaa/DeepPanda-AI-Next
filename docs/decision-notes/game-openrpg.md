# OpenRpg decision note

- Domain: C#/.NET building blocks for RPG rules and data, not a complete rendering engine.
- Decision fit: useful when a game needs reusable RPG concepts (templates, runtime template data, effects, abilities, attacks) and the team wants to compose them in its own engine/application.
- Architecture evidence: root `README.md` distinguishes static `Templates` from runtime `TemplateData`; `src/OpenRpg.Core/Effects/` contains effect abstractions; `src/OpenRpg.Combat/` separates attacks, abilities, and effects. The Battler demo has `src/OpenRpg.Demos.Battler/Code/Scenes/Battle/BattleScene.cs`, `.../Combat/TurnManager.cs`, and `.../Models/ActionType.cs` (`BasicAttack`, `Ability`, `UseItem`, `Flee`). Unit tests include `src/OpenRpg.UnitTests/Combat/DefaultAttackProcessorTests.cs`.
- Decision boundary: borrow the data/rules separation and explicit battle actions; do not treat the demo as proof that the package supplies a complete game engine or production-ready networking.
- Verification scope: README, source/test path inventory, and selected small declarations inspected without building or running.
- Provenance: `%USERPROFILE%\Downloads\OpenRpg-master.zip`; SHA-256 `3cdbad2ab8ce35430060bdf9f34088151a50081ed16e1c5ff516fa522c49b6ac`; archive root `OpenRpg-master/`; reviewed 2026-10-05. Check the archive's `LICENSE` before reuse.
