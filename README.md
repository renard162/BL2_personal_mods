# Borderlands 2 Personal Mods

Personal repository containing mods, tools, configuration files, and save backups for a heavily customized Borderlands 2 installation.

## Installation

The best-performing configuration tested uses Proton 11.0-3. Select this version in the Steam compatibility settings and set the following launch options, including the DLL overrides required by ReShade:

```ini
PROTON_USE_WOW64=1 WINEDLLOVERRIDES="ddraw=n,b;d3d9=b;d3dcompiler_47=n,b" %command% -NoLauncher
```

## Repository Structure

| Directory | Description | Notes |
| --- | --- | --- |
| [BL2-Mouse_Remapper](./BL2-Mouse_Remapper/) | X11-compatible script that automatically detects the keyboard and mouse. Scroll Lock acts as the global remapping toggle. When enabled, scrolling the mouse wheel while holding the right mouse button generates left mouse clicks (if the left mouse button is released). When Caps Lock is also enabled and the right mouse button is released, scrolling generates `E` key presses instead. Both directions trigger the respective action once per wheel detent. All other combinations retain normal scrolling. | Designed to reduce mouse button wear when using Jakobs weapons. The Linux script requires Python 3.13 and displays shortcut instructions at startup and via `--help`. An AutoHotkey script for Windows is also included. |
| [BL2-Players_Setter](./BL2-Players_Setter/) | Memory editor that simulates additional players to increase game difficulty. | Must run within the game's Proton prefix: `protontricks-launch --appid 49520 "BorderlandsNumPlayersSetter.exe"`. |
| [BL2-Profile_Editor](./BL2-Profile_Editor/) | Game profile editor with its own launch script. | Running in a separate Wine prefix is recommended. |
| [BL2-Save_Editor](./BL2-Save_Editor/) | Gibbed's Borderlands 2 Save Editor, including a Wine launch script. | Running in a separate Wine prefix is recommended. |
| [BL2-Save_Manager](./BL2-Save_Manager/) | Cross-platform graphical tool that displays save filenames, character names, classes, levels, and read-only status, and allows toggling read-only permissions for selected saves. | Supports Linux (Steam/Proton) and Windows. Requires Python 3.13 and Tkinter. No third-party Python packages required. |
| [Pre_patch_angel_cutscenes](./Pre_patch_angel_cutscenes/) | Original pre-patch Angel cutscene videos. | Restores Angel's original in-game appearance. |
| [PythonSDK_mods](./PythonSDK_mods/) | Backup of the PythonSDK mods used in the game, including their configuration files. | Requires the Borderlands 2 PythonSDK. |
| [ReShade_profile](./ReShade_profile/) | Custom ReShade preset applying subtle color correction and sharpening to simulate higher-resolution textures. | Improves visual quality without increasing texture resolution or the associated texture memory footprint, an important consideration given the game's 32-bit address space limitations. |
| [UCP_Plus](./UCP_Plus/) | Personal fork of the Unofficial Community Patch (UCP), containing custom settings, gameplay modifications, and additional mods. | Includes quality-of-life and farming improvements, as well as targeted nerfs to excessively overpowered gear. |
