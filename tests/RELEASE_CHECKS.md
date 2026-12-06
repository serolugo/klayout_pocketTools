# Pocket Tools 1.2.2 — checks before tagging

Last run on 5 December 2026 on Windows with KLayout 0.30.13:

```powershell
python -m unittest discover -s tests -v
```

Result: **48 runner tests, 4 skipped, 2 errors**. The two errors
(`test_pdk_progress` spinner and `test_pdk_remove` worker cleanup) come from the
mock console lacking a `timer` attribute; they predate this release work and
are not product failures, but should be fixed before tagging. This includes an isolated
process of the same native KLayout, with an offscreen Qt interface and a
temporary `KLAYOUT_HOME`. It does not change the settings of the main instance.

## Checked automatically

- `boxify`: plain rectangle, rectangle with redundant collinear vertices, L
  shape, hole, rotated diamond and zero-area geometry. Mixed selection with
  polygons, Boxes and text; instances and polygons of a subcell are skipped.
  Layer, properties and geometry are kept. A single Undo restores every
  converted polygon.
- Booleans: two partially overlapping rectangles, all five operations and both
  A/B orders through `ObjectInstPath.seq`. The differences change and the
  symmetric operations keep their result. A single Undo restores both shapes.
  Ties allow union/intersect/xor and reject both differences; an empty
  intersection keeps the originals; different layers and instances/subcells are
  rejected.
- `merge`: native Merge Shapes action on a selection, an empty selection and
  Undo. `stretch`: Partial mode and focus on the `canvas` widget, from the
  console. Visible warning while Partial is active; repeating `stretch`, typing
  `move` or pressing **Back to Move** turns Partial off. The warning also
  follows native tool changes. `move` is in the help and in Tab completion.
- Dispatcher: command stored in history, Python assignment to a name `merge`,
  multiline block and help listing every new command.
- Consoles: order Python → Ruby (no shell tab), Python first, hide all, bring
  Python back through the menu action, keep session and history, close with X
  and bring it back. Themes and Consoles coexist in both load orders; reloading
  the console keeps Themes.
- Layer search: existing native integration suite.
- Activity log (6 December 2026): `test_activity_log.py` in an offscreen
  KLayout (editing mode). Menu actions are logged by their QAction (as keys
  and toolbar buttons trigger them) with the menu path and checked state;
  edits by their Undo name, not again on Undo; the cell shown, selections,
  status bar messages and console commands; menus added later are hooked by
  the next scan; files older than 14 days are pruned and today's file has
  every entry. New entries are echoed, dimmed, in the console in front
  (Python or Ruby), not in the other; console commands are not echoed again;
  Consoles → Show Log turns the echo off while recording goes on; `log('python
  box')` lists only lines with every word.
- Read only and editable (6 December 2026): same run. File → Make Read Only
  sits after Refresh, leaves the Box tool for Select, disables KLayout's
  Edit → Delete for the view, makes boxify refuse and logs a mode entry; a new
  view starts editable and each view keeps its state; Make Editable restores
  the menus; dispose gives every view its edits back and removes the item. The
  viewer-mode restart is not run (it would restart KLayout).
- Clean removal (6 December 2026): `test_clean_uninstall.py` installs the
  package in a temporary `KLAYOUT_HOME` whose `klayoutrc` holds the Solarized
  Dark canvas color left by older versions, starts KLayout (offscreen GUI) and
  closes the main window. With the package active the canvas is themed and M
  is bound, but the saved `klayoutrc` has `background-color` auto, the Pocket
  key bindings at their default and `layers-always-show-source` false. The
  native Layers search options left by older versions (filter on, case
  sensitivity off) are KLayout's defaults again, with and without a layout
  open (the search bar sets those buttons while it runs). A second
  start themes again; a canvas color set by the user survives the theme and
  removing the package. The old code fails this test (`#002b36` != `auto`).
  Pending by hand: cancelling the close with unsaved layouts keeps the theme.
- Console Tab completion (6 December 2026): Unix style in both consoles. One
  match is completed; several complete only their shared start and are listed
  in columns (PowerShell list names for paths); no cycling. The input bar is
  thinner (line height plus a few pixels).
- Layer presets (6 December 2026): native suite in a temporary `KLAYOUT_HOME`.
  A group with two layers, a hidden layer and a reordered layer come back
  exactly after resetting the list; a layer added to the layout later is kept
  at the end; names are sanitized, overwritten, deleted and kept per
  technology; applying is one Undo step; the presets bar sits under the layer
  tree (and goes away with the layer search), shows the applied name, has no border and a theme shade, has square Delete
  and Open Folder buttons at its right with monochrome icons in the text color
  (Delete removes the selected preset and is disabled when none is selected), lists the presets with the applied one checked and applies
  from the menu. Visible check: menu, Save dialog, replace confirmation and
  status message.
- DRC contrast: native Info panel, light blue description in Dark/Graphite/
  Solarized Dark, original blue restored in Light/Solarized Light and automatic
  update when the content changes. Bold text, red errors, grey comments and
  links are kept. The color is applied inside the document update, without
  waiting for the timer; tested with consecutive changes without processing Qt
  events. Real DRC tree with clean, failing and waived rules: green pixels
  captured in all five themes, readable selection and green restored on
  deselection. Qt check of the text fix limited to the Salt dialog, without
  network access or changes to installed packages.
- Bindkeys (5 December 2026): M/K/S/E assigned at startup and no other action
  keeps those keys. S toggles Partial/Move, K starts the ruler and M Move. A
  conflicting key (Ctrl+S) is freed and restored when no longer used. The
  dialog blocks duplicates, trims sequences to one key, saves
  `pocket-bindkeys.json`, and reloading the macro reads the settings without
  duplicating menus. Setup is only checked through its menu path: it opens a
  modal dialog. Custom commands: `boxify` and a Python line run in the Python tab
  without clearing the user's input; they do not run with a pending multiline
  block; invalid syntax, empty rows and repeated keys are rejected; adding and
  removing rows updates the Tools menu and the settings persist.
- `restart` reopens the layouts: it saves a session before closing and passes
  it with `-u`; checked in native KLayout that file, cell and zoom come back.
  If closing is cancelled the session is deleted; if only unsaved layouts are
  open, it restarts without a session. The session leaves the window flagged
  maximized but at normal size; `restart` saves the real placement and applies
  it again (normal, then maximized). Tested with `restart` + `y` typed in the
  console: the new window comes up maximized with the layout.
- Settings search (5 December 2026): sits right after Help and survives a menu
  rebuild. Indexes the hidden Setup dialog (more than 100 options) without
  opening it, plus Tool Options, Reader Options, Writer Options, Technology
  Manager and the on/off menu options. "Background color" opens Setup on
  Display › Background and highlights the option; the box is left empty.
  "Big polygons" opens the modal Reader Options on the GDS2 tab and highlights
  it. A Technology Manager entry selects its page once the dialog shows. A
  Tool Options entry shows the dock on the Path tab. View › Show Grid toggles
  and toggles back. Earlier manual check of the Setup results list, click and
  Enter with the first match.
- Search bar commands (5 December 2026): every visible, enabled menu action is
  a command with its shortcut; a probe menu item runs once when chosen; tool
  modes are commands, not on/off options; Pocket Console commands run in
  the Python tab (`help` checked); Pocket Tools → Search Commands and Settings… has
  Ctrl+Shift+P and focuses the box.
- Multiline console input (5 December 2026): Shift+Enter adds a line with the
  indentation kept (one level more after `:`), Shift+Tab dedents, the input
  keeps a fixed one-line height with a contrasting bar color taken from the
  theme palette, its text line level with the prompt and a slim line bar at the
  left of the prompt only while the block has more than one line; Enter runs the Python block and echoes the final
  expression; ↑ on the first line recalls the block
  and keeps what was being typed, which ↓ brings back; with nothing older ↑
  leaves the input as it is and inside it moves the
  cursor; syntax errors and exceptions are reported; lines pasted into a
  pending `...` block continue it; Ruby runs a three-line block. Reloading the
  console no longer leaves the old visibility timer running.
- Title bars (5 December 2026, visible check): Solarized Dark colors the caption
  of the main window and the Tip dialog with the theme window color; switching
  to Solarized Light recolors it at once (cream caption, dark title text).
- Shell in Python and Ruby (6 December 2026): `echo` typed in the Python and
  Ruby tabs (prompt `klayout>>` in both) runs in the shared PowerShell session
  with its output in the same console; `cd inner` moves the shell, Python's
  `os.getcwd()` and the dock title; `ls = 5` then `ls - 1` stays Python;
  `!Write-Output` forces the shell in Python and `.Write-Output` in Ruby, where
  `!nil` stays Ruby (`=> true`); `puts 6 * 7` stays Ruby; a bound command
  (`run_command`) never starts the shell; stderr comes back (git's "fatal: not
  a git repository", PowerShell's missing-path error), which the old
  PowerShell tab also lost. Unit tests cover the routing rules (commands, code,
  defined names, keywords, `!` and `.`, excluded words like `exit` and `r`)
  and the cached PATH lookups.
- All user-facing text is in English (console, editing commands, bindkeys,
  layer search, settings search and PDK messages); assertions follow it.
- Pocket Console version and `grain.xml` match: 1.2.2.
- Manager regression: existing tests. Only user-facing messages changed in
  `pocket_pdk.py` and `pocket_sky130.py` (translated to English).

Skipped: directory symlinks are not available for this user, and the SKY130
startup test because the installation it expects is not available. The Windows
junction tests do pass. This does not validate the SKY130 PCells or their
dependencies; the manager is still experimental.

## Pending in the visible Windows interface before creating v1.2.2

- Normal start from Salt: check how the themes and search bars look at the
  usual display scaling.
- Select A with a click and B with Shift + click; repeat with the clicks
  reversed. Confirm differences and symmetric operations on that real
  selection. Repeat with a selection rectangle to check the tie message.
- Run `stretch` and drag an edge and a path end with the mouse; check the
  result and Undo. The automated test checks mode and focus, it does not
  simulate that interactive gesture.
- Show/hide each console from the menu, close the dock with X and bring it
  back, with a floating and a docked dock. Confirm look and focus when coming
  back from other applications.
- Bindkeys: press M, K, S and E with the canvas focused; open
  Pocket Tools → Bindkeys…, capture a new key and check how it looks in each
  theme.
- Settings search: open a Reader Options, Technology Manager and Tool Options
  result by hand and check the highlight in each theme.
- Multiline input: paste a multi-line block into each console and run it;
  run a menu command (e.g. Save As) and a console command from the search bar.

**No tag was created.** Parametric history is not part of 1.0.
