# AnyRPG Core decision note

- Domain: C# RPG engine/project for Unity; content creators supply visual assets and story content while the project provides common RPG functionality.
- Decision fit: choose when the target is specifically a Unity-based RPG and its existing content authoring, ability, character, and game-manager systems fit the project.
- Constraints: the archive README names Unity `6000.3.10f1`; verify the exact Unity version and package compatibility before opening or migrating. This is not a standalone framework for a non-Unity runtime.
- Architecture evidence: `README.md`; `Assets/AnyRPG/Core/System/Scripts/Abilities/Ability/Ability.cs`; `Assets/AnyRPG/Core/System/Scripts/DataModels/CharacterSkillData.cs`; `Assets/AnyRPG/Core/System/Scripts/GameManager/` and `.../Input/`. The archive has a root MIT `LICENSE`.
- Verification scope: README, license, and source path inventory inspected statically; no Unity project was opened or executed. The filename/path inventory is evidence of subsystems, not proof of their runtime behavior.
- Provenance: `%USERPROFILE%\Downloads\AnyRPGCore-master.zip`; SHA-256 `1b7fb2b38ed665ef515a6340858ca84fc46b55340ab033b19cc7727e4d4be839`; archive root `AnyRPGCore-master/`; reviewed 2026-10-05.
