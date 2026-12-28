---
name: Pixel Local Dictation
description: Crate B2 — kraft card printed in two inks, one fixed light scheme for the recording panel and every screen.
colors:
  surface: "#F3E9D4"
  surface-container: "#E9DCC1"
  surface-container-high: "#DDCEAF"
  on-surface: "#1C1A12"
  on-surface-variant: "#4E4838"
  outline: "#6D6550"
  outline-variant: "#C7B999"
  primary: "#A52E07"
  on-primary: "#FFFFFF"
  primary-container: "#FFD8C6"
  on-primary-container: "#3A0E00"
  inverse-primary: "#FFB59A"
  secondary: "#2E4A21"
  on-secondary: "#FFFFFF"
  secondary-container: "#CFE0BC"
  on-secondary-container: "#13240A"
  error: "#8A1145"
  on-error: "#FFFFFF"
  error-container: "#F8D7E3"
  on-error-container: "#3D0019"
typography:
  title-large:
    fontFamily: "Big Shoulders Display"
    fontWeight: 800
    fontSize: "26sp"
    lineHeight: "30sp"
  title-medium:
    fontFamily: "Big Shoulders Display"
    fontWeight: 800
    fontSize: "18sp"
    lineHeight: "22sp"
  title-small:
    fontFamily: "Big Shoulders Display"
    fontWeight: 800
    fontSize: "15sp"
    lineHeight: "20sp"
    letterSpacing: "0.03em"
    fontFeature: "tnum"
  label-large:
    fontFamily: "Big Shoulders Display"
    fontWeight: 800
    fontSize: "16sp"
    lineHeight: "20sp"
  label-medium:
    fontFamily: "Big Shoulders Display"
    fontWeight: 700
    fontSize: "14sp"
    lineHeight: "18sp"
  body-large:
    fontFamily: "Public Sans"
    fontWeight: 400
    fontSize: "16sp"
    lineHeight: "25sp"
  body-medium:
    fontFamily: "Public Sans"
    fontWeight: 400
    fontSize: "14sp"
    lineHeight: "20sp"
rounded:
  none: "0dp"
  disk: "35dp"
spacing:
  inset: "24dp"
  panel-inset: "12dp"
  status-indent: "56dp"
  hairline: "1dp"
  rule: "2dp"
components:
  toolbar:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.on-surface}"
    typography: "{typography.title-large}"
    height: "64dp"
  microphone-disk:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    rounded: "{rounded.disk}"
    size: "70dp"
  paused-continue:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    rounded: "{rounded.none}"
    width: "64dp"
    height: "56dp"
  paused-stop:
    backgroundColor: "{colors.surface-container}"
    textColor: "{colors.on-surface}"
    rounded: "{rounded.none}"
    width: "64dp"
    height: "56dp"
  paused-discard:
    backgroundColor: "{colors.surface-container}"
    textColor: "{colors.error}"
    rounded: "{rounded.none}"
    width: "64dp"
    height: "56dp"
  history-row:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.on-surface}"
    typography: "{typography.body-large}"
    padding: "12dp 24dp"
  icon-button:
    textColor: "{colors.on-surface-variant}"
    size: "48dp"
---
# Design System: Pixel Local Dictation — Crate B2

## Overview

**Creative North Star: "Kraft card printed in two inks."** Red-orange (primary) and rind green (secondary) on a warm card ground, a condensed display face for everything that is a name, a time or a count, and a plain sans for what the owner reads. One fixed **light** scheme for every surface: the recording panel, inline choice, Settings, Dictionary (list, add/edit sheet, empty state), History (list, detail, empty state, status slot, dialogs, marks sheet) and Snackbars. Benchmark-only guide screens may stay plain. The light panel next to a dark keyboard is deliberate (owner decision).

The marks sheet is labelled "Marks explained". Discard is final at once.

**Key Characteristics:**

- One fixed light theme, no dynamic colour
- Two inks: red-orange primary, rind-green secondary
- Condensed display face for titles, times and counts
- Square corners, 2dp rules, 1dp hairlines
- One mark per History row, one sentence per mark
- Undo after delete; Discard take final at once

Source of truth: `app/src/main/res/values/{colors,themes,type}.xml`, `app/src/main/res/font/*`, `app/src/main/res/drawable/ic_*.xml`, the layouts named below, `RecordingPanel.kt` (`renderPanel`), `PanelFrame.kt`, `RecordingRingView.kt`, `PreparingArcView.kt`, `HistoryRows.kt` (`HistoryMarker`). Frontmatter keeps Android dp/sp.

## Colors

`Theme.Dictation` (parent `Theme.Material3.Light.NoActionBar`) is the only application theme. No DayNight, no `values-night`, no dynamic colour. The panel inflates from a `ContextThemeWrapper` with the same theme (the input method service's own theme is the platform's). Hex values live only in `app/src/main/res/values/colors.xml`; layouts, drawables and Kotlin resolve roles (`?attr/colorPrimary`, `MaterialColors.getColor`).

| Role | Used for |
|---|---|
| surface | Screen ground, menus, sheets, dialogs, the field inside the panel ring |
| surfaceContainer | Recording panel ground; highlighted mark in the marks sheet (with a 4dp onSurface start bar, since the fill alone barely differs from the sheet) |
| surfaceContainerHigh | Search field, switch track off |
| onSurface | Status, titles, transcripts, markers, Stop outline, Continue's selected ring, timer rule, 2dp rules, Snackbar ground (inverse) |
| onSurfaceVariant | Private-field line, explanations, times in meta, counts, trash icons |
| primary | Microphone disk (every state), recording ring, Preparing arc, Continue fill, recording marker |
| onPrimary | Glyphs on the disk and Continue |
| inversePrimary | Snackbar Undo |
| secondary / secondaryContainer | Switch on; History warning row |
| onSecondary | Switch thumb on |
| outline / outlineVariant | Panel top rule, resting ring hairline, switch off edge / row hairlines, arc track, timer track |
| error / errorContainer | Discard take (dashed), Clear History…, Delete Collected takes, the confirm button of their dialogs (Cancel stays onSurface) / corpus collection banner |

Tertiary roles follow secondary so no Material lavender appears. Elevation overlay is off (`elevationOverlayEnabled=false`): sheets, dialogs and menus are the plain surface, never primary-tinted. The toolbar's popup overlay has no Material parent, so the overflow menu keeps the app's roles instead of Material's baseline. Contrast (WCAG 2.x, `ThemeContrastTest` resolves them from the theme): text pairs ≥ 4.5:1 (panel status 12.8, private-field line 6.7, glyph on disk 7.0, primary on panel 5.17, Snackbar Undo 10.2), essential indicators ≥ 3:1 (resting ring 4.27, markers 14.4, Discard edge 6.89, switch on 8.22, switch thumb on its track 9.92 on and 3.73 off). Error and red-orange are close in lightness (1.33:1), so a destructive control is never told apart by colour alone: Discard is the only dashed button, carries the trash glyph and sits apart; with no Undo after it, that is the whole protection against a slip, and the safe action is preselected.

## Typography

Bundled in `app/src/main/res/font` (SIL OFL 1.1, `app/licenses/`): **Big Shoulders Display** 700/800 and **Public Sans** 400/600, static instances subset to Latin. Public Sans has no capital ẞ; Android falls back to the system face for that one glyph.

| Role | Where | Face |
|---|---|---|
| titleLarge | Toolbar and sheet titles | Big Shoulders Display 800, 26/30sp |
| titleMedium | Panel status, empty-state title | Big Shoulders Display 800, 18/22sp |
| titleSmall | Day headers, row times, detail meta, every count | Big Shoulders Display 800, 15/20sp, +0.03em, tabular figures |
| labelLarge | Buttons, Undo, Snackbar action | Big Shoulders Display 800, 16/20sp |
| labelMedium | Private-field line, banner, editor feedback | Big Shoulders Display 700, 14/18sp |
| bodyLarge | Rows, transcript, Settings rows, menus | Public Sans 400, 16/25sp |
| bodyMedium | Explanations, mark sentences | Public Sans 400, 14/20sp |

**The Display Rule.** Names, times and counts are in the display face; anything the owner reads as prose is Public Sans. Everything is sp and survives font scale 2. Transcripts and the panel status use `breakStrategy="high_quality"` and `hyphenationFrequency="normal"`; the status also `lineBreakWordStyle="phrase"` for German compounds.

## Layout

Screens and rows sit on a 24dp inset; the recording panel on 12dp, with the private-field line indented 56dp to the status. Targets are at least 48dp; 56dp on the panel (status row); the paused buttons draw 64×56dp inside 76×68dp targets. The Settings switch row has 12dp above and below its label. Portrait and landscape are laid out separately; 600dp of width splits the two landscape panels.

## Elevation & Depth

**The Flat Card Rule.** No shadows beyond Material's own sheet/Snackbar scrim; rules and hairlines carry structure. Motion is functional only: the recording ribbon follows loudness, the Preparing arc turns. With animations off both have a still form that reads correctly (static ring; segmented ring).

## Shapes

Corners are 0dp everywhere (`ShapeAppearance.Dictation.Square` on every corner family, buttons, FAB, fields, sheets, dialogs, Snackbars, switch) except the microphone disk and its ring. A 2dp onSurface rule closes every toolbar and the panel's top edge (outline); 1dp hairlines separate rows. The switch is square: a 52×32dp track (layer-sized, `app/src/main/res/drawable/switch_track.xml`) and a thumb drawn inside a 32dp cell (`switch_thumb.xml`): rind-green track and a white 20dp thumb at the end when on, a surfaceContainerHigh track with an outline edge and a 16dp outline-ink thumb at the start when off (position, size and colour differ).

## Components

### Recording panel (`app/src/main/res/layout/ime.xml`, `app/src/main/res/layout-w600dp-land/ime.xml`, `app/src/main/res/layout-land/ime.xml`, `panel_status.xml`, `panel_stage.xml`, `panel_choice.xml`)

Status block (both orientations): Back (48dp, labelled by state), status (titleMedium, polite live region) with its mark slot directly after the words, the private-field line (lock glyph at 16/14 of the label size, so it scales with the font, + labelMedium, plain, no box, indented to the status, 56dp) and below them a blank space three bodyMedium lines high (two beside the private-field line in landscape, so a private field costs the editor no height). The panel never shows a take's words, in any state. The blank space keeps the height: the editor above does not resize and the microphone does not move under the thumb. The panel inflates without AppCompat's view factory, so its layouts use platform `android:tint` and `android:drawableStart`. Portrait: a 200dp stage under it. Landscape: the stage sits under the right thumb (272×148dp on the phone, wide enough for the trio; square 148dp under 600dp); the panel is compact so the editor stays visible; extract mode is never used. The status column keeps 8dp of its own below the blank space.

| State | Status | Stage | Back label |
|---|---|---|---|
| Idle | Tap the microphone to record | red-orange 70dp disk, 28dp mic glyph, hairline ring around a pale field | Back to keyboard |
| Recording | Recording | same disk, Stop square; red-orange soft ink following loudness: it reaches outward unevenly, thickens and drifts in shape (static ring that only thickens with animations off) | Pause and choose |
| Paused | Paused | three icon buttons in one row at one height, each drawn 64×56dp (26dp glyph) inside a 76×68dp target: Continue (filled, fixed 3dp selected ring 3dp outside the fill, focused), Stop and insert (outlined, 16dp after it), Discard take (dashed error, drawn 72dp from Stop; 52dp in the landscape stage); tooltips and content descriptions carry the words | Continue recording |
| Preparing text… | Preparing text… | no disk: a 64dp red-orange arc (5dp stroke) on an outline-variant track; with animations off a static segmented ring | Hold text and choose |
| Still preparing text | Still preparing text | Keep preparing text (filled, `hourglass_top` glyph, not play) and Discard take | Keep preparing text |
| Unable to insert text | Held text. Status says what to do and whether the text is safe, wrapping to as many lines as it needs: "Unable to insert text. Copy it, or find it in History." (the take's editor keeps History) or "Unable to insert text. Copy it now. It is not saved." (it does not); the `edit_off` mark sits right after the words in every sub-state except the unconfirmed one. A write after a rotation that the read-back could not confirm says "Could not confirm the insert. Check the field, or copy the text." with the Insertion uncertain mark (not `edit_off`; same controls). After a first Back on held text: "Press Back again to discard the text.". The held text itself is not shown | no disk, no ring: two framed icon buttons like the paused choice, each 64×56dp inside a 76×68dp target: Copy text (filled primary like Continue, `content_copy`, focused; copies, drops the text and returns to the previous keyboard at once; no tooltip) and Discard text (dashed error). Narrow landscape (`layout-land`): the two buttons stack in the stage (2×68dp in 148dp), the blank space stays in the column, so the panel keeps the height of the other states | Back to keyboard. Back never writes to the clipboard: on held text the first Back only shows the warning (the arrow then reads "Discard text and go back"), the second discards the text and leaves |

**The One Disk Rule.** The microphone disk is one colour in every state; the glyph and status say what it does. Portrait and the phone's landscape (`layout-w600dp-land`): the choice takes the stage's place, under the thumb that held the microphone; the panel height is unchanged while Stop or Discard is decided. A narrower landscape window (`layout-land`) falls back to the status column, with the stage left empty. Rotation rebuilds the panel from the take's state (choice, Preparing, held text) and never starts, stops, chooses or discards. Held text (plan B, owner 2026-11-13) lives in memory only while the state shows, and only for the app the take started in and the panel still shows in: Discard text, a second Back on uncopied text (or a first Back after a copy), screen off (a lock during a take also refuses to hold its text, after unlock too) and another app's editor clear or refuse it; a rotation, an input restart and a tap on the field keep it, and a rotation cancels the Back warning. Discard text, like Discard take, leaves Idle with the microphone tap needed. The corpus collection banner is errorContainer; a running take shows it if it started with collection on; between takes it shows whether a take started now would be collected, so never once all three language groups are full.

**Discard take is final at once** (owner, 2026-11-11). From either choice: nothing inserted, nothing in History, late output ignored; the panel shows Idle at once and a new take needs the microphone tap (a rotation right after never starts one). No Undo in the panel; History's delete keeps its Undo. Lifecycle rule: [insert once, after Stop](docs/adr/0002-insert-once-after-stop.md).

### Settings (`app/src/main/res/layout/settings.xml`)

The shared toolbar structure: MaterialToolbar (64dp, "Dictation", title on the 24dp inset) and its 2dp rule outside the scroll; system bars inset the page. Rows on the 24dp inset, ≥64dp, separated by hairlines: Dictionary (term count) and History (saved count, "N saved", spoken "History · N"), counts in titleSmall before a chevron. A "Corpus collection" section header over a 2dp rule, then (release only; the lab build has no switch) the MaterialSwitch row "Collect takes for development" over a hairline and its bodyMedium explanation; while the stored collection state cannot be read, a bodyMedium onSurface line saying collection is off and that Delete Collected takes starts again; the fill level of each language group in titleSmall ("German: 12 of 300", English, Unclear language), "N recordings saved", and "Delete Collected takes" as an underlined error-colour text button with the trash glyph, behind a MaterialAlertDialog with a title, which says that exported Collected takes go too, that Take records stay and that exported ones wait for the pull. Turning the switch off while files are kept (exported Collected takes included) opens the same dialog with "Keep" as the neutral answer. Below it, an "Export" section header over a 2dp rule, its bodyMedium explanation, the outlined "Export" button, and one status sentence in bodyMedium onSurface (polite live region), absent until the tap: "Exporting…" (button disabled), "Moved N Take records and N Collected takes to the export folder", "Nothing to export" or "Export failed". The line survives a rotation and goes on leaving Settings or deleting. While an Export runs, "Delete Collected takes" is disabled (onSurface at 38%), and switching collection off asks about deleting only after the Export has ended.

### Dictionary (`app/src/main/res/layout/dictionary*.xml`)

Same toolbar and rule; explanation, a square search field (surfaceContainerHigh ground, no box mode, so Material never shifts its text at font 1.3× or 2×; magnifier, clear; the hint centred on the magnifier at every scale), count and languages in titleSmall over a 1dp ink rule; these four scroll away with the list and return on the first scroll up (`AppBarLayout`, `scroll|enterAlways`). Rows on the 24dp inset with hairlines and a 48dp trash. Portrait: a square extended Add term FAB filled primary like every other commit. Landscape: Add term is a top-bar `ic_add` action instead, so nothing covers rows or trash buttons. An empty dictionary shows the explanation and its state line only: no search, count, languages or rule. The add/edit bottom sheet (square, `BottomSheetDialog`). Portrait: the title, the commit button (Add / Done, ≥96dp) and Close in its header row over a 2dp rule; only the field and feedback scroll beneath (`NestedScrollView`, weight 1; the header never scrolls away). Landscape (`layout-land`): one compact header row of field (no floating label; "Word or phrase" is the placeholder and the pane title names the sheet), commit and Close, with the field's error directly under it inside the header, so the error shows above the keyboard at font 2×; feedback and the spelling hint scroll beneath the rule. The feedback line ("Only on this device") shares the helper and error inset (40dp) at every font scale: the app keeps Material's helper inset at 16dp and 4dp above from font 1.3× up. Fields set `flagNoExtractUi`. Semantics are unchanged: per-entry save, Undo Snackbar after delete, validation on the field ([PRODUCT.md](PRODUCT.md)).

### History (`app/src/main/res/layout/history*.xml`, `app/src/main/res/menu/history.xml`, `HistoryActivity.kt`, `HistoryRows.kt`)

- **List.** Header item "History keeps no audio." (scrolls away), then day headers (Today, Yesterday, "Mon 9 Nov"; with the year in other years) in titleSmall over a 1dp ink rule. Rows lead with the time (titleSmall), one 24dp mark slot under it, the preview (two lines, bodyLarge), a trailing 48dp trash. No text chips. A row is one accessibility node: "time, preview, mark sentence"; long-click is relabelled "Copy transcript", "Delete transcript" is a named action, the trash ("Delete transcript from <date>: <first words>") is the only nested target. Long-press copies the full transcript. Android confirms the release copy. The lab build shows “Copied to the lab clipboard”. Empty state: left-aligned title and hint, the same pattern as Dictionary's state line.
- **Overflow menu.** "Marks explained" (info glyph; short enough to fit the popup at font 2×) then "Clear History…" (error colour), which keeps its confirmation dialog: a title, one plain sentence ("Deletes 4 saved transcripts and 1 take in progress. Clipboard copies and Collected takes stay.", naming only the parts that are non-zero), an error-coloured "Clear" beside a neutral Cancel, no Undo.
- **Detail.** Title: the day. Meta "14:05 · 23 words" ("12 words so far" while recording). The mark's sentence is a 48dp button with the glyph and a chevron; it opens the marks sheet at that mark (highlighted, selected). Delete is a 48dp icon action at the end of the top bar, with a content description and tooltip. The transcript is selectable. Copying a selection in the lab also uses the lab clipboard.
- **Marks sheet.** A square `BottomSheetDialog` on the plain surface: every mark with its glyph, name and one sentence, and "No mark — Finished and inserted." Opened from a detail line, that mark's row is surfaceContainer with a 4dp ink start bar (`app/src/main/res/drawable/mark_highlight.xml`).
- **Delete model** (unchanged): one transcript, no dialog, the row goes at once, Snackbar Undo for 8 s; storage is touched when the window ends or the page is left.
- **Status slot** (unchanged behaviour): one slot holds the page's own state as a plain line, else one pending warning as a secondaryContainer row with a 48dp Dismiss. Never two.
- **Privacy.** Secure window (also the sheet). History keeps transcript text out of logs, intents and saved state. Release copies to the system clipboard as plain text, and lab copies stay in the app.

### Glyphs and markers

Material Symbols Sharp (FILL 0, wght 400, opsz 24; Apache 2.0) as vector drawables, plus two custom glyphs on the same 24dp grid. Actions: `ic_arrow_back`, `ic_mic`, `ic_stop` and `ic_play_arrow` (transport, FILL 1), `ic_delete`, `ic_content_copy`, `ic_history`, `ic_lock`, `ic_info`, `ic_more_vert`, `ic_chevron_right`, `ic_close`, `ic_add`, `ic_search`. No two glyphs share a silhouette; pause, play and stop never appear in a marker slot. Play means only Continue recording: Keep preparing text carries the preparing mark's `hourglass_top`.

| Mark (`HistoryMarker`) | Glyph | Sentence (detail line, TalkBack, sheet) |
|---|---|---|
| Still recording | `radio_button_checked`, red-orange | Still recording. The text so far is saved. |
| Preparing text | `hourglass_top` | Still preparing text. It appears when ready; open it again in a moment. |
| Cut short | custom: text lines stopped by a solid cut bar | Cut short. Words at the end may be missing. |
| Unable to insert text (not inserted / not attempted) | `edit_off` | Unable to insert text. Copy it to use it. |
| Insertion uncertain | custom: outlined, unboxed "?" at 3dp | Insertion uncertain. Check the app before you paste. |

**The One Mark Rule.** At most one mark per take, by precedence: in progress, cut short, unable to insert, uncertain. A finished, inserted take carries none. Marks are onSurface except the recording mark. On the panel a mark shows only when nothing else shows the state (today: Unable to insert text). The Unable to insert text state is a held-text choice, see the panel table.

## Do's and Don'ts

### Do:

- **Do** resolve theme roles; hex values only in `app/src/main/res/values/colors.xml`.
- **Do** give every state words: status text, content descriptions and tooltips on icon-only buttons, one sentence per mark.
- **Do** keep 48dp targets (56dp on the panel) and check font scale 2 in portrait and landscape.
- **Do** keep Undo after deletion in History and Dictionary.

### Don't:

- **Don't** add DayNight resources, dynamic colour or a second theme.
- **Don't** round corners (except the microphone disk and ring) or add shadows.
- **Don't** put more than one mark on a row, or put transport glyphs in a mark slot.
- **Don't** add an Undo window to the panel's Discard take (removed by the owner, 2026-11-11).
- **Don't** add a global Save step to the per-entry editor or promise accuracy gains for new terms.

Verification: host — `ThemeContrastTest`, `HistoryRowsTest`, `HistoryScreenTest`, `SettingsScreenTest`, `ReleaseSettingsTest` (switch drawing and states, fill levels, delete offer), `ReleaseExportTest` (Export status, delete removing exported Collected takes and no Take record), `TakeControllerTest` (Discard final at once from both choices and through a rotation), `RenderPanelTest` (every panel state, mark after the status, private-field line in landscape at font 2), `PanelLayoutTest` (choice layout at font 2 portrait/landscape, landscape choice in the stage), `DictationProductionLifecycleTest` (the service: panel recreated on rotation, returned finishing panel); `RecordingPanelTest` and the panel gallery (`PanelGalleryTest`; where its images are: [tools/visible_change.py](tools/visible_change.py) `--help`); `SettingsHistoryScreenshotTest` (gallery screens, portrait at font 1× and 2×: Settings, overflow menu, one detail per mark, marks sheet, clear dialog, warning dismissed through its button), `HistoryLayoutTest` (320dp at font 2×), `RecordingRingViewTest` (soft ink reaches outward and changes shape; stays inside a short stage), `DictionarySettingsTest` in `testBenchmark` (portrait list, search, duplicate error and commit target, in the default look and in light at font 1.3×; no captures), `DictionaryEditorRecoveryTest` (landscape sheet row and error, landscape list header and Add term, search hint and error inset at font 1.3×); device — `DictionarySettingsTest` in `androidTest` (`files/lab/dictionary-settings/phone-land-font2-*`: the add sheet in landscape at 2× with the keyboard's place drawn as a labelled block).
