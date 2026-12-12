# Changelog

All notable changes to FolderDex are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

**فارسی:** [CHANGELOG.fa.md](CHANGELOG.fa.md)
**Official repository:** ohammadjafari-dev/FolderDex](https://github.com/mohammadjafari-dev/FolderDex)

## [Unreleased]

### Added

- Relocation advisor (read-only) — 🧭 in the library toolbar: a three-page
  dialog that answers ONE whole-library question — "if every category were
  laid out from scratch, where would it belong, and what does it take to
  get there?"  Page 1 keeps the compact per-category answers (the four
  classic questions plus an optional "must be on this drive" pin, saved
  with the config) and the drive sheet: per physical disk — partitions of
  one disk shown together — the kind (NVMe / SATA SSD / HDD / unknown,
  probed live and manually correctable), the Windows-disk flag, "use for
  the library", "not sure about its health" and the reserve percent
  (SSD 15% / HDD 5% by default)
- The result page shows the best FINAL arrangement: per-drive cards with
  the four-line space accounting (free now / after the outgoing / what must
  arrive, net of what is already there / final free and its distance to the
  reserve), a from→to list, and the suggested manual carrying order
  simulated against the REAL free space — at every step only what fits is
  carried, so two categories can swap between almost-full drives; when the
  order still deadlocks, it names the temporary space needed and where.
  "The layout is achievable" and "carrying it out wants temporary space"
  are two separate messages
- Honest global deficit — only titles that fit on NO eligible drive count,
  each byte exactly once (never more than the whole library), with the
  blocking rule named (a drive switched off, a suspect drive refusing hard
  data, the reserve, or plain lack of space); a category that fits whole on
  no drive splits at TITLE level across the fewest drives — no title is
  ever cut in two
- After a hand-done move, "📍 Register new location" lives on the result
  page: a fully-moved root is re-pointed, a partly-moved one gains a NEW
  root for the same category, and the moved titles' info (watch state,
  rating, cover) travels to the new path; the library rescans afterwards.
  Nothing is ever moved, copied or deleted by the app

### Changed

- Real packing onto "the right drive" — the root fix for the "useless
  analysis": a capacity bug in the multi-drive split (staying pieces never
  left the drive's room budget) made the coherence pass cancel every
  arrival and collapse the whole plan into "nothing has to move". Every
  category now holds a CLAIM on every drive (speed-hungry data on the SSD,
  bulk media on the HDD, no-preference data only for the least churn) and
  when a drive is over-committed, the coherence pass EVICTS the weakest
  claim — with a partial retreat (titles that fit nowhere keep their
  current drive) and a lock on categories that were forced to stay, so
  nothing ping-pongs and no byte ends up homeless. On a real machine this
  consolidates the local AI models onto the fast drive I, moves anime and
  animation to the HDD D, and honestly splits whatever genuinely cannot
  fit one place. Placement runs two sweeps per tier (whole-fitting
  categories placed before the multi-drive monsters), the split verdict
  now names the exact shortfall ("to sit in one place, about X more room
  is needed — the most free room on any eligible drive right now: Y"), the
  AI-models and games presets answer "no" to the dependency question so a
  destination is always suggested, and the "below the reserve" line is red
  only when THIS layout pushes a drive under its reserve — drives already
  below reserve get a neutral note instead of a warning
- Consolidation first — a category scattered over several drives is
  gathered onto exactly ONE drive in the final layout, chosen by the
  category's size, its importance (the user's answers) and each drive's
  kind (NVMe / SATA SSD / HDD). The result page opens with a
  "📋 What goes where" list and the advisor never blesses the current
  scatter as "already fine"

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
