# Pocket Tools 1.2.2

Themes, consoles, layer search, editing commands and bindkeys for KLayout 0.30.12.

<p align="center">
  <img src="images/console.png" alt="Pocket Console with Python and Ruby tabs">
</p>

## Install and get started

**Method 1.** Close KLayout and extract the package into its data directory:
`%USERPROFILE%\KLayout\salt\` on Windows. Open KLayout in editing mode.

**Method 2.** Open **Tools → Manage Packages**, find Pocket Tools and install it.
Updates appear in its **Update Packages** tab.

**Removing it** (Manage Packages → Uninstall) leaves KLayout as it was after the
next restart. Pocket does not keep its changes in KLayout's own settings: the
theme's canvas color, the keys taken by Pocket bindkeys and the Layers panel's
own search options (filter, case sensitivity) go back to yours whenever
KLayout closes, and Pocket applies them again at each start. A
canvas color you choose in **Setup** is kept. Pocket's own files in the KLayout
folder (`pocket-theme.txt`, `pocket-bindkeys.json`, `pocket-layer-presets`)
stay as data and can be deleted by hand. The optional `macros/pocket_bindkeys.rb`
profile (below) changes KLayout's key bindings on purpose and is not undone.

- **Pocket Tools → Themes:** Dark, Light, Graphite, Solarized Dark and
  Solarized Light. The last theme is saved; layer colors are configured separately.
  On Windows the title bar and window border of KLayout and its dialogs follow
  the theme: on Windows 11 they take the theme's window and text colors (the
  teal of Solarized Dark, the cream of Solarized Light...); on Windows 10 they
  are dark for Dark, Graphite and Solarized Dark and light otherwise.
  DRC descriptions use light blue in dark themes for readability; light themes
  retain native blue. The DRC tree keeps native status colors, including green
  for rules with no outstanding errors. Marker and layer colors are unchanged.
- **Pocket Tools → Consoles:** show or hide Python and Ruby independently.
  Python opens first. If you hide every console, restore the dock by enabling
  any console from this menu. Hiding a tab preserves its session and history.
- **Activity log**, shown in the console in front: what happens in the
  session, as in the command logs of commercial EDA tools. See below.
- **File → Make Read Only / Make Editable**: turn editing off and on for the
  current layout view. See below.
- **Shell inside Python and Ruby**, as in EDA tools that mix Tcl and the shell:
  a line whose first word is a shell command (`git status`, `ls -la`, `dir`,
  `cd ..`, `Get-ChildItem`, a program on the PATH) runs in PowerShell (Bash on
  Linux) and its output appears in the same console. Code (`x = 1`, `dir()`,
  `os.getcwd()`) and names you defined (`ls = 5` makes `ls - 1` Python) stay in
  the language. A leading `!` forces the shell in Python and a leading `.` in
  Ruby (`!` is negation there). Only typed lines fall back to the shell: bound
  commands (bindkeys, search bar) and `run()` scripts stay in the language.
  Python and Ruby share one shell session: `cd` moves both, and the dock title
  shows the current directory. Errors written to stderr (git's `fatal: ...`)
  are shown too. **Tab** completes shell commands and paths; **Ctrl+Shift+C**
  ends the session.
- **Layer search**, above Layers: filter by name or `68/20`, use `*` and `?`
  wildcards and see the match count. **Esc** or **×** clears the search;
  **/** from the layer list focuses the search bar and **Enter** returns to
  Layers. Filtering does not change visibility in the drawing.
- **Layer presets**, a bar under the layer list (like the search bar above it): save the
  current layer list under a name and apply it again later. A preset keeps
  which layers are on, their order, groups, colors and styles (every layer
  tab). Presets are kept per technology; layers of the layout missing from a
  preset are added at the end, and applying one is a single Undo step.
- **Search bar**, in the menu bar right after Help (**Ctrl+Shift+P** focuses
  it): type part of any command or setting, words in any order (`save as`,
  `flatten`, `boxify`, `background`, `grid`, `gds2`…).
  - **Commands:** every menu action, shown with its shortcut (File → Save As,
    Edit → Selection → Flatten, tool modes…), and the Pocket Console commands
    (`boxify`, `xor`, `restart`…). Choosing one runs it.
  - **Settings:** **File → Setup**, the **Tool Options** of the current tool,
    **File → Reader Options** and **Writer Options**, the **Technology Manager**
    pages and the on/off options of the menus (View → Show Grid…). The dialog
    opens on that page, or the dock on that tab, and the option is highlighted
    for a moment; a menu option is toggled, like clicking it.

  Pick a result or press **Enter** for the first match; **Esc** clears the box.
  The shortcut is the menu item **Pocket Tools → Search Commands and Settings…**,
  so it can be changed in File → Setup → Key Bindings.

<details>
<summary>Show the theme and console menus</summary>

<p align="center">
  <img src="images/select_theme.png" alt="Pocket Tools → Themes" width="420"><br>
  <strong>Choose a theme</strong><br>
  Pocket Tools → Themes
</p>

<p align="center">
  <img src="images/show_console.png" alt="Pocket Tools → Consoles with all three consoles enabled" width="420"><br>
  <strong>Show or hide consoles</strong><br>
  Pocket Tools → Consoles
</p>

</details>

### Themes

| Dark | Graphite |
| --- | --- |
| [![Dark theme](images/dark_theme.png)](images/dark_theme.png) | [![Graphite theme](images/graphite_theme.png)](images/graphite_theme.png) |
| **Solarized Dark** | **Solarized Light** |
| [![Solarized Dark theme](images/solarized_dark_theme.png)](images/solarized_dark_theme.png) | [![Solarized Light theme](images/solarized_light_theme.png)](images/solarized_light_theme.png) |

The screenshots show the fixed SKY130 inverter GDS linked below;
they neither require nor demonstrate that its PCells are loaded.

### Layer search

Filter by name or layer/datatype using the search bar above Layers.

<p align="center">
  <img src="images/search_layer_bar.png" alt="Layer search filtering by nw and displaying the match count">
</p>

### Layer presets

The **Layer presets ▾** bar under the layer list lists the presets of the
current technology; choosing one applies it and the bar shows its name. **Save Current Layers As…** asks
for a name (an existing name asks before replacing it). The two square buttons
at the right, with monochrome icons in the theme's colors, delete the selected
preset after asking (trash) and open the folder with the `.lyp` files
(folder), stored under
`pocket-layer-presets/<technology>` in KLayout's data folder. They are normal
layer properties files, so **File → Load Layer Properties** also reads them.

## Console and editing

In the Python tab, `help` lists the commands. Enter each command on its own,
outside a pending Python block. Both tabs show the `klayout>>` prompt (the tab
says Python or Ruby) and `...` indicates continuation.

**Multiline input** in all three consoles: **Shift+Enter** starts a new line
and **Enter** runs everything at once. The input stays one line high and
scrolls for longer blocks, with a slim orange bar at the left of the prompt that
shows there are more lines; the input bar is lighter than the output in
dark themes and darker in light ones, following the theme. Pasted
code keeps its lines. In Python the new line keeps the indentation (one level
more after `:`), **Tab / Shift+Tab** indent and dedent inside a block, and the
value of a final expression is shown, like the interactive prompt. Typing a
block line by line with `...` still works.

**Tab** completes commands like a Unix shell: `bo` → `boxify`, `str` →
`stretch`, `rev` → `reverse-difference`. When several choices match, Tab
completes only the part they all share (`pdk install gf` → `gf180mcu`) and the
output lists the choices in columns. With an empty input, Tab lists all
commands. Completion leaves Python expressions and pending multiline
blocks unchanged.

| Command | Action |
| --- | --- |
| `help` | Show console help. |
| `merge` | Run native Merge on the selection. |
| `boxify` | Convert exactly rectangular polygons into Boxes. |
| `stretch` | Toggle Partial and Move; Partial edits edges or endpoints. |
| `move` | Return to Move to move whole shapes. |
| `union` | Union A ∪ B. |
| `intersect` | Intersection A ∩ B. |
| `difference` | Subtract B from A: A − B. |
| `reverse-difference` | Subtract A from B: B − A. |
| `xor` | Symmetric difference: regions belonging to exactly one shape. |
| `restart` | Ask for confirmation to restart KLayout and reopen the open layouts. |

Python helpers: `fit()` fits the layout in view; `view()` and `cv()` return the
active view and CellView; `run('script.py')` executes a script; `clear()` clears
the output and `project()` returns the console's working directory.

`merge` uses native Merge. `boxify` converts exactly rectangular polygons into
Boxes, preserving layers and properties in a single Undo, and reports converted
and skipped counts. Redundant collinear vertices are accepted; holes, notches,
diagonals, instances and objects outside the editable cell are skipped.
`stretch` activates Partial and focuses the canvas: moving an edge, vertex or
path endpoint **changes its shape**. The console displays a warning while Partial
is active, including when enabled through the native tool. To move whole shapes
again, click the button to return to Move, enter `move` or repeat `stretch`.
Both commands support Tab completion. Numeric displacements are deferred to a
future release.

For Boolean operations, select **A with the first click** and add **B with
Shift + click**. Both must be shapes with area, on the same layer and in the
active editable cell. `union` computes A ∪ B; `intersect`, A ∩ B; `difference`,
A − B; `reverse-difference`, B − A; `xor`, the symmetric difference. They replace
both shapes in a single Undo. Invalid selections or empty results leave the
originals intact. If selection sequence numbers tie, subtraction commands ask
you to select A first and then B with Shift; symmetric operations still work.
Parametric history is deferred to a future release.

```python
fit()
run('my_macro.py')
for i in range(3):
    print(i)

```

**↑/↓** browses history (on the first or last line of a multiline input; in
between they move the cursor) and **Ctrl+L** clears output. `restart` asks for `y/n`
confirmation and respects KLayout's unsaved-changes dialog. Before closing it saves
a KLayout session, so the new window reopens the same layouts with their cell,
zoom and layer settings, at the same place and still maximized if it was. Layouts that were never saved to a file cannot be
reopened; if only those are open, KLayout restarts empty. The console assigns
**F** to Fit at startup.

### Activity log

What happens in the session appears in the console you have in front (Python
or Ruby), dimmed, one line each with time and kind:

```
14:03:20  cell     TOP in chip.gds
14:03:41  action   Display › Zoom Fit
14:04:10  select   3 objects selected
14:04:30  python   boxify
```

It records menu and toolbar actions (also when run by their key), edits as
they enter the Undo history, opened files and the cell shown, selections,
technology changes, status bar messages and the commands typed in the Python
and Ruby tabs (recorded, not echoed again). **Pocket Tools → Consoles → Show
Log** turns the echo off and on; logging always runs. In the Python console,
`log('words')` lists the last lines that have every word (`log('edit')`,
`log('python box')`). Each day is appended to `klayout-<date>.log` in
`pocket-logs` in KLayout's data folder, kept for 14 days; **Open Log Folder**
in the same menu shows it. Two edits in a row with the same name (two moves)
show as one line, because KLayout only exposes the name of the last edit.

### Read only and editable

**File → Make Read Only** turns editing off for the current layout view: the
edit tool goes back to Select, KLayout disables its editing menus and tools for
that view, and Pocket's edit commands (merge, boxify, stretch...) refuse to
run. The item then reads **Make Editable** and turns editing back on. Each
view keeps its own state; new views open editable.

KLayout sets editing or viewer mode for the whole application when it starts.
If it runs in viewer mode, **Make Editable** offers to restart it in editing
mode, reopening the open layouts (it asks about unsaved changes first).

## Bindkeys

Pocket Tools assigns one-key bindkeys at startup:

| Key | Tool |
| --- | --- |
| **M** | Move: move whole shapes. |
| **K** | Ruler. |
| **S** | Stretch: toggle Partial and Move, like the `stretch` command. |
| **E** | Setup: KLayout preferences (File → Setup). |

The tools also appear in **Pocket Tools → Tools**. To change them, open
**Pocket Tools → Bindkeys…**, click a field and press the new key; **×**
leaves a tool without a key and **Restore defaults** returns to M/K/S/E. The
dialog blocks duplicates and lists other KLayout actions that use the same key:
saving frees the key from them, and their original binding comes back when
Pocket stops using it. Keys are saved in `pocket-bindkeys.json` in KLayout's data
directory. Typing in the console or the layer search is not affected.

**Custom commands.** In the same dialog, **+ Add command** adds a row with a
command and its key. The command is what you would type in the Python tab: a Pocket
command (`boxify`, `xor`, `reverse-difference`…) or one line of Python (`fit()`,
`run('my_macro.py')`). Pressing the key runs it in the Python console, shows the
result there and in the status bar, and leaves your current input untouched. It
does not run while a multiline Python block or a `y/n` question is pending.
Custom commands also appear in **Pocket Tools → Tools**; **Remove**
removes a row. Restoring defaults only resets M/K/S/E.

For the rest of the Lugo bindkey profile, run `macros/pocket_bindkeys.rb` from
the Ruby macro editor: **P** polygon, **B** Box, **T** text, **Ctrl+S** path and
**Ctrl+D** clear rulers. It is applied only on request and skips any key already
used by Pocket bindkeys.

## PDK manager — experimental

**Work in progress — experimental use, not recommended at this time.**
The manager is under development and outside this release's recommended workflow.
Its commands remain available in the Python tab:

```text
pdk help
pdk list
pdk status sky130
pdk install sky130
pdk install gf180mcuD --source "C:\My PDKs\gf180mcuD"
pdk remove sky130
pdk restart
```

`pdk help` shows help; `pdk list` lists the catalog; `pdk status <id>` shows
diagnostics; `pdk install <id> [--source <path>]` installs or imports a PDK;
`pdk remove <id>` removes the managed copy; `pdk restart` requests restart
confirmation. Quote paths that contain spaces.

Python calls also work: `pdk("status", "sky130")` and
`pdk("install", "gf180mcuD", source=r"C:\My PDKs\gf180mcuD")`.
**Tab** completes PDK commands and IDs. Installation and removal run
in the background; read the final message and restart when prompted.
`pdk status sky130` distinguishes installed technology from registered PCells
and reports detected dependency errors.

## Remaining Windows checks

Automated tests use native KLayout with Qt running without a visible window.
**Mouse gestures** means selecting A with a click and B with Shift + click,
reversing that order, selecting both with a selection rectangle and dragging an
edge or endpoint after `stretch`. Those real gestures still need manual checks;
A/B sequence numbers, geometry, Undo and focus have already been verified by API.

**Windows appearance** means reviewing themes, readability and control sizes at
your usual display scaling, plus showing, hiding and restoring the dock in both
floating and docked positions. These are pending manual checks before tagging,
not confirmed defects. See the [test report](tests/RELEASE_CHECKS.md).

Package and Pocket Console version: **1.2.2**. The
[Salt.Mine](https://sami.klayout.org/) listing uses the summary in `grain.xml`.
Complete the Windows checks before creating the `v1.2.2` tag.
[MIT license](LICENSE); PDKs retain their own licenses.
