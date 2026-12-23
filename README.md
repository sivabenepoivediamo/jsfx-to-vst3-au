# JSFX to VST3 and Audio Unit

Every `.jsfx` file in this repository (any folder) is built into its own plugin, named after the file: a VST3 on Windows, macOS and Linux, plus an Audio Unit on macOS.

## Use
Push a `.jsfx` file, or run "Build plugins" from the Actions tab. When the run finishes, the plugins are attached to a GitHub Release (see the Releases page of the repo):

    JSFX-Plugins-Windows.zip
    JSFX-Plugins-macOS.zip
    JSFX-Plugins-Linux.zip

Each zip holds one `<name>.vst3` per script. The macOS zip also holds one `<name>.component` (Audio Unit) per script.

- **Rolling release:** every push (or a manual run with the tag field left empty) replaces the release tagged `latest`, so it always matches the current scripts. Plugins you removed or renamed disappear from it.
- **Versioned release:** run "Build plugins" manually and type a tag such as `v1.0` in the `tag` field. That release is kept as it is.

Nothing is committed back to the repository. Local build: `python build.py`, output in `dist/` (git-ignored).

## Plugin windows
- Scripts with a `@gfx` section show their own GUI.
- Scripts without one get a generated slider view. Up to 10 sliders are shown in one column, up to 24 in two columns and more in three, so every control is visible without scrolling. Window height is capped at 900 px; beyond that the list scrolls.

## Limits
- Scripts must be self-contained: no `import` or `filename:` lines. Files need the `.jsfx` extension.
- Scripts with audio inputs build as effects. Others build as instruments (route MIDI output to a synth track).
- Audio Unit effects that use `midirecv` are built as "music effects" so they can receive MIDI. In Logic Pro they appear under MIDI-controlled effects.
- Each script adds several minutes to the build, and longer on macOS, which builds both formats.

## Install
Unzip, then copy the plugins to the matching folder:

| OS | Format | Folder |
| --- | --- | --- |
| Windows | `.vst3` | `C:\Program Files\Common Files\VST3\` |
| macOS | `.vst3` | `~/Library/Audio/Plug-Ins/VST3/` |
| macOS | `.component` | `~/Library/Audio/Plug-Ins/Components/` |
| Linux | `.vst3` | `~/.vst3/` |

The macOS builds are not notarized. After copying, remove the quarantine flag from each plugin you installed, for example:

    xattr -dr com.apple.quarantine ~/Library/Audio/Plug-Ins/Components/<name>.component
    xattr -dr com.apple.quarantine ~/Library/Audio/Plug-Ins/VST3/<name>.vst3

Then restart your DAW and rescan plugins if needed.

## Audio Unit validation
The macOS build runs Apple's `auval` on each Audio Unit. A failure is shown as a warning in the run log and does not block the release, so check the log if a plugin does not appear in your DAW.

## Licences
Built from ysfx (Apache-2.0) and JUCE (AGPLv3 or commercial). Check these before distributing the plugins.
