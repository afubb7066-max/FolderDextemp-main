# Changelog

All notable changes to FolderDex are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

**فارسی:** [CHANGELOG.fa.md](CHANGELOG.fa.md)
**Official repository:** [mohammadjafari-dev/FolderDex](https://github.com/mohammadjafari-dev/FolderDex)

## [Unreleased]

### Added

- Relocation advisor (stage 1, read-only) — 🧭 in the library toolbar: the
  current map of every category (root, drive type SSD/HDD, titles, size),
  four per-category answers saved with the config, and a suggestion with its
  reasons spelled out. Categories another program depends on are never
  advised to move, the suggested target keeps its headroom free, and nothing
  is moved, copied or deleted — after a hand-done move, "📍 Register new
  location" re-points the root and the library rescans automatically
- Advisor suggested plan — the 🧭 dialog now answers the whole-library
  question "where does every category go?": suggested moves are placed
  sequentially, each seeing the space the earlier plan steps consumed and
  freed (moves that free an SSD go first, bigger categories pick first),
  the top "📊 Suggested plan" panel groups the plan by target drive — one
  bar per involved drive drawn as it will look AFTER the plan (gold = the
  categories landing there) with one plain line per move — and when
  nothing fits it says so honestly: "about X more free space is needed on
  drive Y"

### Changed

- Per-category usage bars are gone: the drive-space picture lives once, in
  the suggested-plan panel (a drive that only frees space shows how much
  it gives back), so each category section stays a verdict, its reasons
  and its four answers
- A category spread over several drives now gets ONE consolidation target
  ("all files of this category belong on Drive Y") instead of a dead-end
  spread warning: the preferred tier (SSD/HDD) first, else the current
  drive with the most free space, and an honest "no drive can hold it in
  one place" when nothing fits
- "🔁 Refresh map" is now "🔄 Check and analyze again"

### Fixed

- Advisor verdict chips translate at call time — the module-level constants
  froze the first import's language, so a Persian user could get English
  chips ("⚠ Not enough space")
- "1 categories" → "1 category" in English UI texts

## [1.0.0] - 2026-11-18

The first stable release — everything below is what FolderDex 1.0.0 is.
Fixes found before publication are appended as one-line bullets under this
section; after publication every fix gets its own version number
(Semantic Versioning: 1.0.1, 1.1.0, ...).

### Added

- A portable, offline library on multiple drives — movie, series, anime,
  game, book and course folders (plus loose files) become browsable title
  cards; everything stays next to the app, with no installer and no internet
  at run time
- Covers and automatic previews — video, archive, PDF and image thumbnails
  in a WebP cache next to the app; custom folder covers (animated GIF/WebP
  included); only changed files are rebuilt
- Watch/read tracking with resume — mpv, PotPlayer and VLC playback resumes
  exactly where you left it
- Ratings, favorites, watch-state filters, the recents list and the
  "what to watch tonight" pick
- Editable per-category colors that repaint the sidebar, cards and the
  details badge
- The missing-path manager — after merging a backup, folders that moved to
  another drive are re-pointed automatically; missing items can be re-pathed
  or removed, and unplugged drives are skipped
- Automatic single-file `.mcbak` backups — written only when something
  actually changed, with a non-destructive merge restore and a safety
  snapshot before any full replace
- A bilingual English/Persian interface (full RTL) with eight themes, and
  Persian-localized standard buttons
- Library stats per category — real watched/read/marked percentages with
  in-progress counts
- Smooth display on large libraries — cards are prepared before they are
  shown and performance modes follow the disk type (SSD or HDD)

### Fixed

- The smart "what to watch tonight" pick died silently on a fragile module
  import — the dialog now reads the watched total straight from the library
  store, and a smoke test constructs the dialog on every test run
- Stopping the poster worker also invalidates in-flight jobs now, so closing
  the app right after a long video-watching session no longer lingers while
  stale thumbnail work drains
- The startup splash screen ignored the selected theme — it now wears the
  active theme in all eight palettes (panel, border, texts and the progress
  track) and floats as a rounded card on a translucent window, so light
  themes no longer show a white edge around it
- A dedicated FolderDex logo — a folder holding a title-index grid with a
  play marker (vector source: assets/logo.svg) — replaces the placeholder
  icon; used as the app icon, in the splash screen, for the EXE icon and
  in the README headers
- Brand icon refined — the play marker is gone (it read as a video player),
  the folder is larger and one grid tile now carries the amber "in-progress"
  accent used across the app; the vector source and the PNG are finally the
  same design and render clean with no gray edge ring
- The rectangular halo around the rounded logo in the sidebar and on the
  splash card — the generic widget background painted behind the transparent
  label corners; both logo labels are now explicitly transparent

### Security

- Backup restore hardened: ZIP-bomb and path-traversal checks, no planted
  player executables, and an exact report of which sensitive parts were
  skipped
- Archive extraction is capped during the write and isolated in a private
  staging folder; malicious member paths and UNC escapes are blocked
- Scans skip symlinks and junctions; `desktop.ini` icon paths must stay
  inside the title's own folder (no outbound network connections)
- Win64 memory-safety fix in the ctypes/GDI layer — pointer-sized structs,
  correct handle release and 64-bit-safe return types
- Dependency floors pinned to the security-fix versions and verified at
  launch
