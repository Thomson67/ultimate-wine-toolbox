# Ultimate Wine Toolbox for Batocera

[English](README.md) | [Français](README.fr.md)

**Ultimate Wine Toolbox** is a Wine / Proton / UMU toolbox designed for Batocera.

Created by **Thomsonito**.

**[Stable version v0.11.11](https://github.com/Thomson67/ultimate-wine-toolbox/releases/tag/v0.11.11)**

## New in v0.11.11

Toolbox menus now find `.wsquashfs` archives in subfolders of `/userdata/roms/windows`. Relative paths distinguish games with identical filenames. Extraction and recompression keep the game in the selected folder.

[v0.11.11 release notes](release-notes/v0.11.11.md)

## New in v0.11.10

The **Wine Runner Starter Pack** now includes **wine-proton-v44** (Wine-Proton 11.0-1 with the Batocera 44 controller patch) and **GE-Proton-11-16-UMU**. Batocera 44 already ships Wine-Proton, so the Starter Pack excludes **wine-proton-v44** from both full and individual installation on that version. UMU uses the directory name `GE-Proton11-16-UMU`.

[v0.11.10 release notes](release-notes/v0.11.10.md)

## New in v0.11.9

Wine prefixes without `autorun.cmd` now appear in Winetricks and WSquashFS updates. Without a `DIR` directive, updates use the existing `drive_c/game` directory. ReShade can also list executables for manual selection.

[v0.11.9 release notes](release-notes/v0.11.9.md)

## New in v0.11.8

Game selectors now find Windows games when `/userdata/roms/windows` is a symbolic link to another disk. This includes AntiMicroX Pad2Key conversion, MangoHud, ReShade, DXVK, WSquashFS and maintenance. Per-game settings keep the Batocera path.

[v0.11.8 release notes](release-notes/v0.11.8.md)

## New in v0.11.6

- Choose community ReShade presets and bundles or AntiMicroX profiles from EmulationStation’s advanced game options. Control which catalogue options appear under **Settings → EmulationStation options**.
- Switch between installed ReShade presets and reuse downloaded AntiMicroX profiles directly in EmulationStation. Disabling ReShade also supports recognized bundled `.asi` injectors.
- Install the Batocera 44 graphics bundle with DXVK 3.1.1, VKD3D-Proton 3.0.1 and DXVK-NVAPI 0.9.2.

[v0.11.6 release notes](release-notes/v0.11.6.md)

## New in v0.11.5

- Enable the Toolbox settings you want to see in EmulationStation, including installed DXVK / VKD3D bundles, MangoHud, AntiMicroX, ReShade and virtual input.
- Show a compatible game's launcher on every start, or use the controller as a mouse with Hotkey + L3.
- Launch a game after installing ReShade to prepare a preset. View or manually select the executable when creating or updating a WSquashFS.

[v0.11.5 release notes](release-notes/v0.11.5.md)

## New in v0.11.4

- Updates use original save destinations and create a safety copy before testing.
- Compression interruptions restore native links. Relaunches retain prepared progression and also work during creation.

[v0.11.4 release notes](release-notes/v0.11.4.md)

## New in v0.11.3

- AntiMicroX. Remove a game assignment or delete a profile after manually deleting its suspended Pad2Key file. The original mapping is kept in the recovery directory.

[v0.11.3 release notes](release-notes/v0.11.3.md)

## New in v0.11.2

- WSquashFS creation and updates. Switch DXVK / VKD3D bundles from the test game's options and choose whether to save the setting for the final archive.
- AntiMicroX. Duplicate an existing profile for a game and edit its copy independently of the shared profile.

[v0.11.2 release notes](release-notes/v0.11.2.md)

## New in v0.11.1: community bundles

ReShade ZIP bundles can be submitted directly, searched and installed after
moderator approval. Exports retain only used shader dependencies and selected
add-ons. Online limits: 16 MiB ZIP / 64 MiB expanded. The service requires an
updated Worker, D1 schema and private R2 PACKS binding; until enabled, the
Toolbox retains the ZIP and explains why submission is unavailable. Existing
INI sharing remains compatible.

[v0.11.1 release notes](release-notes/v0.11.1.md)


## Features

- French / English interface
- UMU Runner Toolbox integration
- Wine Runner Starter Pack, with a list of installed and missing runners
- classic Wine runner management
- classic GE-Proton support, including 11.x (Batocera v44 recommended)
- Global and per-game MangoHud controls: display profiles, hidden mode, Vulkan VSync (including Mailbox) and OpenGL VSync; optional advanced custom FPS limiter
- DXVK / VKD3D-Proton / DXVK-NVAPI bundles, Batocera 40–44 models and global or per-game selection
- NVAPI version filtering based on known DXVK requirements
- per-game ReShade: installation, toggling, presets, effect templates, API hints and Vulkan under Wine (experimental)
- AntiMicroX: controller profiles, launcher/game switching, in-game editing and Pad2Key conversion
- controller virtual keyboard: global or per-game activation, Hotkey + Select, AZERTY/QWERTY and text cursor keys
- community catalogue: download, share and moderate AntiMicroX profiles and ReShade presets
- Wine bottle maintenance and orphan detection
- runner and DXVK / VKD3D diagnostics
- `.wine` / `.wsquashfs` squash and unsquash tools
- guided WSquashFS creation and existing-archive updates, game testing and operation resume
- external saves through `SAVEDIR` / `SAVEFILES` and additional Winetricks components during creation
- Windows game removal
- safe `batocera.conf` analysis, cleanup, organization and restore
- additive Windows configuration export / import between Batocera machines
- automatic backups before destructive `batocera.conf` operations
- native Batocera Ports launcher and Pad2Key support
- update checks at startup and from the toolbox menu

## New in v0.11.0

- Expanded ReShade catalogue: official standard, full add-on and no-startup-banner builds, with DLL inspection and pinned checksums.
- Local ZIP bundles: add-ons, shaders, textures, configuration and all presets; Henriko/Citra support with ReShade 6.3.3 full add-on support.
- Multiple presets per game, details, rename, duplicate, export and removal, including missing games, through a global manager.
- In-game Page Up / Page Down switching, autosave and retained edits when manually selecting presets.
- Missing-effect detection when importing an INI preset, with optional installation of recognized shader packs.
- Selectable display themes and corrected Xorg terminal colors.
- Fixed artwork installation and live EmulationStation gamelist synchronization, including grouped Ports.

Community ReShade sharing still supports `.ini` presets; complete ZIP bundles are imported locally.

[v0.11.0 release notes](release-notes/v0.11.0.md) · [Bundle and preset guide (French)](docs/RESHADE_PACKS.fr.md)

## Fixed in v0.10.2

- More reliable returns after game tests: reuse the existing ES return launcher without reloading the game collection when it is unchanged and already indexed.
- Avoid duplicate return requests while the Toolbox launcher is starting.
- More detailed return timings and HTTP status information in the launch log.

[v0.10.2 release notes](release-notes/v0.10.2.md)

## Fixed in v0.10.1

- Load per-game keyboard settings in one batch, with a loading message.
- Dedicated list for managing games with explicit keyboard rules.
- Simplified keyboard menu, 10-second preview and updated help under Documentation.

## New in v0.10.0

- Optional controller keyboard, enabled per game or globally, with priority over AntiMicroX while typing.
- Save detection: rank INI-only folders lower while preserving evidence such as sav and slot filenames.
- Game return: bring the Toolbox terminal back to the foreground when it remains behind EmulationStation.

## Fixed in v0.8.1

- WSquashFS updates: offer to replace links already present in new game files at known save locations.
- Reject stale temporary save targets and check pending updates before compression. Save copies remain available for recovery.

[v0.8.1 release notes](release-notes/v0.8.1.md)

## New in v0.8.0

- AntiMicroX: launcher-only or separate launcher/game profiles, selected using
  Xorg/XWayland window titles, classes or executables.
- Edit each role in game or without launching, record windows again and retest
  saved rules from the game's menu.
- Complete community sharing of profiles and rules; export one or several game
  configurations to one local ZIP and assign them to games on the target machine.
- Grouped removal: game configurations and unassigned profiles, with protection
  for profiles still referenced elsewhere.
- WSquashFS updates: choose whether to retain save-data backup copies created by the operation after success.

The `.wine` → community share → import for the same `.wsquashfs` game workflow
was validated on the Batocera v44/labwc test
machine. See the [guide index](docs/README.md),
[AntiMicroX guide](docs/ANTIMICROX.md) and
[French launcher walkthrough](docs/ANTIMICROX-LAUNCHERS-TEST.fr.md).

[v0.8.0 release notes](release-notes/v0.8.0.md)

## New in v0.7.2

- Fixed game launches with the AntiMicroX editor open on Batocera v44.
- Hotkey+R1 switches on release, without a double return or lost controls caused by R1 mappings.
- AntiMicroX available through Alt+Tab; ES excluded from the switcher only during in-game configuration.

[v0.7.2 release notes](release-notes/v0.7.2.md)

## New in v0.7.1

- Existing AntiMicroX profile assignment now finds local `.wine` and `.pc` games.
- Per-disk mergerfs space checks and archive placement before compression.
- Update recovery when the original archive is missing, clearer error reports and final cleanup before the success message.

[v0.7.1 release notes](release-notes/v0.7.1.md)

## New in v0.7.0

- Winetricks / Wine Mono / .NET available from Tools and compatibility for `.wine`, `.pc` and `.wsquashfs` games.
- Complete Winetricks catalogue, multiple selection and individually skipped installed components.
- WSquashFS: choose the runner’s bottle or extract → install → recompress.
- Explicit Batocera runner choices and better-ranked game suggestions for archive updates.
- Fixed stale graphics DLL links, including DirectX 12 and NVAPI.
- Visible finalization, workers tied to the session and 20 retained logs per category.

[v0.7.0 release notes](release-notes/v0.7.0.md) · [Release history](https://github.com/Thomson67/ultimate-wine-toolbox/releases)

## Installation

Run as `root` on Batocera.

Quick install:

```bash
curl -fsSL https://bit.ly/ultimate-wine-toolbox | bash
```

Direct GitHub install:

```bash
curl -fsSL https://raw.githubusercontent.com/Thomson67/ultimate-wine-toolbox/main/install.sh | bash
```

Installed files are stored under:

```text
/userdata/system/ultimate-wine-toolbox
```

Launch from:

```text
Ports -> Ultimate Wine Toolbox
```

Stable builds can be updated from the toolbox or with the installation command above.

## Toolbox backup and restore

Open **Maintenance → Back up or restore the Toolbox** and choose a destination for the `.tar.gz` archive. It includes global and per-game Windows settings from `batocera.conf`, with the existing Windows export exceptions (global `windows.dxvk` and `windows.dxvk_hud`), AntiMicroX profiles, ReShade presets and packs, Toolbox preferences, EmulationStation options and DXVK/VKD3D bundles.

Custom Wine and UMU runners in `/userdata/system/wine/custom` are optional. Before export the Toolbox shows uncompressed file size and destination free space. Game files, bottles, saves and live recovery journals stay outside the backup.

Close games and EmulationStation settings menus before restoring. The default keeps existing settings and files on conflicts. If you select replacement, the Windows values in the archive take precedence and previous files are kept under `/userdata/system/backups/ultimate-wine-toolbox/before-restore-*/`. Game associations use the original paths. Reassign renamed or moved games, then restart the Toolbox and EmulationStation. Use your own trusted archives.

## Safety

Ultimate Wine Toolbox is designed to remain conservative when modifying Batocera data:

- existing runners are not overwritten automatically
- destructive operations require confirmation
- `batocera.conf` is backed up before modification
- stock Batocera `windows.dxvk` and `windows.dxvk_hud` settings are protected
- external/custom DXVK installations are not removed automatically
- symbolic links are not followed during game deletion
- legacy development-build migration preserves user state before removing old paths

## Windows configuration transfer

Windows configuration exports are stored under:

```text
/userdata/system/ultimate-wine-toolbox/exports/windows-config
```

Imports are additive: existing Windows settings on the target machine are kept. If an imported key already exists locally, the local value has priority.

The stock Batocera settings `windows.dxvk` and `windows.dxvk_hud` are intentionally excluded from exports and imports.

## Logs

Port startup log:

```bash
cat /userdata/system/logs/ultimate-wine-toolbox/port-launch.log
```

Latest Toolbox session log:

```bash
cat /userdata/system/logs/ultimate-wine-toolbox/latest.log
```

## Releases

Stable releases are published in the GitHub **Releases** section:

https://github.com/Thomson67/ultimate-wine-toolbox/releases

## Legacy development-name migration

Installing Ultimate Wine Toolbox over an older development build automatically migrates the useful Toolbox state to the new paths and removes the old launcher, hooks and runtime directories only after the migration succeeds.

Wine/UMU runners, games, saves and bottles are preserved.

## In-app documentation

The main **Documentation** menu groups WSquashFS creation and update guides, Wine prefix templates, MangoHud, DXVK/VKD3D, ReShade, Winetricks/Wine Mono/.NET and AntiMicroX (including launchers, sharing and transfers). Guides are available offline in French and English in a scrolling reader. The templates guide explains their purpose, location and expected format.

## Create a WSquashFS

The guided workflow prepares a Wine prefix and selects the executable **before the first launch**, then lets you test the game, controller and saves. On return, **Review / change the game executable** can correct the launch choice. After a failure, **Install additional Winetricks** adds components to the working prefix with the selected runner before another test.

For saves, choose a folder (`SAVEDIR`), individual files inside the game directory (`SAVEFILES`), or registry saving. Create an actual save during the test to help detection. Created/modified files are suggested but unchecked: logs and settings may appear too. One `SAVEFILES` selection uses one folder; selected files are copied to Batocera saves and removed from the prefix before compression. Batocera recreates their links at launch without moving the game directory.

Compression, integrity checks and pending-operation resume are part of the workflow. After compression, run or skip the final quick check; Cancel preserves the prefix and does not replace an existing archive. Native `SAVEDIR` support requires **Batocera v42 or later**; an optional experimental compatibility patch is available for v41; full integrity checks require unsquashfs `-pf` support. Creation is based on **DreamerCG**’s script.

## Update a WSquashFS

In WSquashFS Management, Update follows Create. Select a Wine-prefix archive, or an existing `.wine` containing `system.reg` and `drive_c`, then a directory containing the updated game files directly. A `.wine` is reused in place; an archive is extracted into a separate test prefix. The source directory is moved into the existing game directory identified from `autorun.cmd` (often `drive_c/game`) of the working prefix. `.pc` archives without a Wine prefix are not supported.

The first test keeps the archive's existing launch command; executable selection is no longer a mandatory step before this test. Check launch, controller input, loading progress and saving again. On return, **Review / change the game executable** lets you correct it and retest. The original runner and game options are copied. Existing links and SAVEDIR/SAVEFILES rules use permanent destinations, with a separate safety copy created before the first test. On return, keep these locations or inspect their files. For an archive without save configuration, select a location through detection or the graphical browser.

After compression, choose to run or skip the full integrity check before replacement. Checking is offered first; Cancel preserves the working prefix and the original archive. At completion, choose backup and replacement of the old archive or direct replacement. The `.backup-…` safety copies made before testing remain available during publication. After success, choose whether to keep or delete the copies created by this operation; active saves and any archive backup remain in place. Older backups are not globally deleted. Changes to `batocera.conf` remain backed up. Compression failure leaves original saves in place. Resume pending updates from the menu. A temporary copy from an older interrupted operation remains available for recovery. Deleting the working prefix is optional at completion.

After replacement, the Toolbox clears the game's Wine bottles so the next launch uses the updated files and settings. It keeps the bottles if the scan is incomplete or another archive has the same filename. In the latter case, the Toolbox warns you before updating. Batocera may share settings and saves between these games even when they are in different folders.

Allow space for extraction, safety copies and the new archive. Native `SAVEDIR=` support requires Batocera v42 or newer. For v41 only, WSquashFS Management offers an experimental boot service with launcher backup and restoration. Enable or disable it from the Toolbox; v40 and .pc launches are not covered.

Updates retain the launch command from `autorun.cmd`, restoring original `start.bat` scripts at the same relative locations. Existing save links retain their exact destinations during tests, relaunches and in the final archive. A link to the shared `/userdata/saves/windows` root allows choosing the game folder to back up before testing. Batch paths are preserved. Native links created for testing are restored in the prefix after interrupted or rejected compression. The working prefix remains available for manual use.

Before the move, the old game directory is renamed `<name>.bak`. The updated directory retains the original name; the source directory disappears from its former location. The `.bak` remains until the game launch is validated, then is removed before recompression. Save links inside the old game directory are restored at the same locations. The move never falls back to an implicit copy. On mergerfs after EXDEV, the Toolbox can move each source part within its physical branch; steps are recorded and failures attempt rollback. Keeping existing save rules no longer requires an additional confirmation.

The test prefix keeps the exact archive name, replacing `.wsquashfs` with `.wine`, including bracket tags. An existing `.wine` directory triggers replace, choose another name, or quit. WSquashFS ES settings take priority; if it has no game-specific settings, existing Wine settings are reused. `batocera.conf` is backed up before changes. A directory containing the updated source cannot be removed; choose another prefix name instead.

Archives retaining save links to an old `.uwt-test-…` directory are refused before game files are moved. Compare the save copies and repair their permanent destinations before retrying. A precompression check also blocks temporary links in pending updates, even when archive integrity verification is skipped. Save copies remain available for recovery.

## DXVK, VKD3D-Proton and NVAPI

**DXVK** translates DirectX 9/10/11 to Vulkan; **VKD3D-Proton** does the same for DirectX 12. Bundles let you choose these components separately from the runner, globally or for an individual game. Per-game selection keeps a compatible combination without imposing the same versions on the entire collection.

**DXVK-NVAPI** provides compatibility with NVIDIA functions used by some games. Available versions are filtered by known DXVK requirements, and known VKD3D limitations are reported. The driver, hardware and runner still matter; NVAPI does not give a GTX the hardware features of an RTX.

A newer version is not guaranteed to work better with an older runner. If changing a bundle breaks a game, test Batocera's default components or an older combination. **Vanilla-Proton-9.0-4 with recent VKD3D** caused DirectX 12 crashes during testing.

### Batocera graphics models

In the DXVK / VKD3D manager, **Install a Batocera model** offers the official combinations from Batocera 40, 41, 42, 43 / 43.1 and 44. The Batocera 44 model uses DXVK 3.1.1, VKD3D-Proton 3.0.1 and DXVK-NVAPI 0.9.2. Versions are pinned, archives are verified with SHA-256, and provenance is recorded in `model.json`. The catalog is stored in `toolbox/data/batocera-dxvk-models.json`.

After installation, select the model globally or per game. NVAPI remains controlled through game settings. Models do not replace your runner, drivers or Batocera configuration: recent VKD3D versions may crash DirectX 12 games with Vanilla-Proton-9.0-4. Models 40 to 42 let you test older graphics components.

## Per-game ReShade

Open **Tools and compatibility → ReShade**, select a game, then **Install / change version and shaders**. Select the actual `.exe` (for some Unreal games, inside `Binaries/Win64`), the game's API **before** DXVK/VKD3D translation, the ReShade version and shader packs. Executable headers determine 32/64-bit architecture. Downloads are on demand; the Starter Pack is unchanged.

Launch from EmulationStation and press **Home** to open ReShade. New profiles skip the tutorial and use **End** to toggle effects; existing customized profiles are preserved. No effect is forced on first launch: enable the effects you want in ReShade. The Toolbox can import a preset `.ini`; its shaders must be available in your selected packs. This uses official Windows ReShade inside Wine/Proton.

- Offered formats: `.wine`, `.pc`, `.wsquashfs`; DirectX 9/10/11/12 and OpenGL. Vulkan under Wine is experimental, using the official Windows loader and a per-prefix layer.
- Launch a `.pc` game once with the selected runner to initialize its bottle before enabling.
- For `.wsquashfs`, managed files go into the bottle's writable layer. The archive stays intact, and ReShade is reapplied when the bottle is recreated.
- Per-game presets/settings are stored under `/userdata/system/ultimate-wine-toolbox/reshade/profiles`. The menu shows the directory. Settings are collected when the game closes and survive runner changes.
- **Disable** restores replaced files. **Uninstall for this game** removes its configuration but retains its preset. Close the game before changing anything. Recognized bundled installations have a separate enable/disable menu. Remove one through its original manager before replacing it with a toolbox installation.
- Shared runner files are not changed. If another tool changed a managed DLL, restoration stops and keeps the backup instead of overwriting that change.
- Logs: `/userdata/system/logs/ultimate-wine-toolbox/reshade-install-*.log` and `reshade-game-event.log`. Required shared libraries/shaders are exposed to UMU while retaining MangoHud settings.
- Batocera does not need `git` or `file`: private adapters download GitHub shader snapshots and read Windows PE headers when these tools are absent. Local shader edits are preserved during updates. The ReShade installer is extracted directly with Python, even if an incomplete system `7z` is present. No system tools are installed.

The backend uses unmodified **[ReShadeLinux 1.3.5](https://github.com/asafelobotomy/reshadelinux/tree/v1.3.5)** by asafelobotomy, continuing kevinlekiller's work; it is downloaded from a pinned revision, verified with SHA-256, and retains its GPL-2.0-or-later license. **[ReShade](https://reshade.me/)** is by crosire and its contributors. Shader pack authors are shown in the picker. Actual rendering compatibility depends on the game and runner; after changing the API, runner or packs, check rendering and shortcuts in game, including under Wayland and UMU.

### Lists, presets, templates and API hints

- The merged **Games with ReShade** list reads managed configurations and the bundled-installation index directly, without scanning the full collection. **All games** retains the fast batch lookup; search accepts part of the name.
- Preset import/export uses **YAD**, including an overwrite confirmation. A path prompt is available without YAD. Close the game before export; its latest preset is collected. The exported `.ini` does not include shader packs: install matching packs on the destination game.
- Templates install packs **directly without a checklist**. **Retro**: ReShade, SweetFX, Legacy Effects (HQ4X), CRT-Royale, RSRetroArch, Crop and Resize, guest(r) (2D-Scaler / 2D-Scaler-level2), plus **4xBRZ**, **5xBR NoBlend** and **AnomalousPixelBlending (APB)**. Effects process the game's final image; settings depend on its original resolution and the desired appearance. **Thomson selection**: ReShade, SweetFX, Legacy Effects, Fubax, qUINT, prod80, AstrayFX, iMMERSE. **Custom selection** opens the checklist; **Reuse current packs** preserves the game's pack selection. Effects are not enabled all at once: import a preset or choose effects in ReShade.

The retro supplement includes `5XBR_NoBlend.fx` and downloads only `4xBRZ.fx` and `AnomalousPixelBlending.fx` from fixed revisions verified with SHA-256. Sources and authors are recorded in `toolbox/data/reshade-extra-shaders.json`; embedded notices are preserved. **spiderh's 4xBRZ port**, based on Libretro, is obtained from its GShade mirror without installing GShade. **APB**, by RdenBlaauwen, is downloaded directly from its repository. **spiderh's 5xBR NoBlend port** is bundled with its source and GPL-2.0-or-later license. HQ4X and guest(r) shaders remain supplied by their respective packs.

In the overlay, look for **xBRZ4x**, **xBR5x_NoBlend**, **HQ4X**, **TWO_D_SCALER**, **TWO_D_SCALER_LEVEL2** or **AnomalousPixelBlending**. For 4xBRZ, its author recommends setting `Strength` to the image height divided by its original height (for example 1080 / 240 = 4.5). 5xBR NoBlend starts with `Strength` set to 1.5. Test these alternatives on 2D games; compare results before combining multiple smoothing filters.
- PE imports and graphical DLL references provide API hints after executable selection. Adjacent `UnityPlayer.dll` is checked when its import is found. Reads are bounded to 16 MiB per file, including WSquashFS files; the archive is not fully extracted. Dynamic loading, engines and wrappers may make detection incomplete. Confirm the choice.
- **PCGamingWiki** lookup is optional and runs only for the selected game: choose the correct page before reading supported APIs. Listing games makes no network requests. The site may block automated access (403 observed); local/manual selection remains available. Listed supported APIs do not establish the active renderer. DirectX 8 or earlier remains outside this direct integration; Vulkan under Wine is experimental.

Inside **Install / change version and shaders**, after executable selection, the API selector offers **Detect the API by launching the game**. Launch runs through EmulationStation; reach the menu or gameplay, then quit normally. After showing the result, the toolbox resumes at API selection for the same executable. It observes Windows DLLs in the game's Wine and UMU prefixes. WSquashFS archives, autorun files and launch variables remain unchanged. Linux Vulkan libraries are not interpreted as evidence of native Vulkan.

Observations supplement executable hints and require confirmation: multiple APIs, wrappers and an existing ReShade installation can affect results. Unknown results keep manual selection available. Observation ends when the game returns, or after one hour without closing the game. The last report is kept per game: rerun it after changing the runner, game version or renderer. Reopening the toolbox also lets you review an interrupted request.

PCGamingWiki searches start with a title stripped of runner annotations and rank matches by similarity. The closest title is offered first; editions and sequels are never selected silently.

**Find / refresh ReShade bundled with games** identifies usual proxy DLL names using ReShade injector metadata. The first scan may take time. Positive and negative archive results are indexed; unchanged archives are not reread. Opening a game also checks for an existing installation. Ordinary lists never inspect archives.

DLLs present only in `drive_c/ProgramData/ReShade` are global resources and do not establish a game installation. Unreadable archives are reported with their reason in `reshade-discovery.log` without cancelling discovery of other games.

Disabling a bundled installation journals and backs up the original proxy DLL, then prevents loading it from the game folder. WSquashFS uses an OverlayFS whiteout in the per-game bottle without changing the archive. Wine/DXVK keeps using its regular system library. Enabling restores the exact DLL or removes its whiteout. **Restore original management** releases toolbox control. Presets, shaders and autorun remain unchanged; the setting is reapplied on subsequent launches and recreated bottles.

Nonstandard DLL names/loaders are listed without automatic control. WSquashFS masking requires Batocera's OverlayFS launcher and whiteout creation on the bottle filesystem; failure preserves the existing DLL. DLLs changed by another tool are never overwritten during recovery: the journal is retained and an error reported. Toolbox removal restores bundled installations it controlled.

## .NET workflow (experimental)

**Tools and compatibility → Winetricks / Wine Mono / .NET** also works outside archive creation. Select a `.wine`, `.pc` or `.wsquashfs` game, then install common components or choose from the complete official catalogue. Its generated list is downloaded and cached for fast access; local `list-all` remains a fallback. Wine Mono / .NET includes diagnosis and snapshot restoration. `.wine` prefixes are edited directly; `.pc` uses the selected runner’s persistent bottle. For `.wsquashfs`, choose either the runner’s bottle or **extract → install → recompress** to include components in the shareable archive. Archive mode starts from the original archive, retains its working copy for recovery and replaces the archive only after full verification; successful publication removes the working copy. Existing bottle overrides are preserved. Launch `.pc` games once with the chosen runner first. A pending archive creation workflow is preserved.

Keep the Toolbox open during compression, verification and finalization. Closing its window interrupts workers attached to that session; the working prefix and recovery state are retained. A publication already in progress finishes its short transaction before stopping. An explicitly requested backup copy may take time and stays visible. Final rename never falls back to an implicit cross-disk copy: if the filesystem refuses atomic rename, the temporary archive is retained and the operation reports failure.

The test workflow distinguishes shared Batocera/runner Wine Mono from prefix installations, supports a verified latest stable Mono MSI or replacement with Microsoft .NET Framework 4.8, and backs up the working prefix before changing it. The game directory is excluded from the backup. Mixed or unidentified .NET states are refused. See the new offline .NET guide; validate installation and a second game launch before archive finalization.

.NET test installations now use local staging outside the ROM directory, preserve TKG link metadata and offer snapshot recovery after incomplete attempts. After each installation, check diagnostics and two game launches with the selected runner; results remain game- and runner-dependent.
