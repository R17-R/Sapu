"""Task queue for the overnight local-model run.

Each task names the files the model may write, the source files it gets as
context, and a precise spec. Test tasks are accepted only when their tests pass.
"""

TEST_RULES = """
Rules for every test file:
- Use pytest and the tmp_path fixture. Create every file and folder you need inside tmp_path.
- Never touch real user folders (Downloads, Desktop, the home folder) and never hard-code C:\\Users paths.
- tests/conftest.py already replaces send2trash, os.startfile, subprocess.Popen and tkinter dialogs
  with safe fakes and points history/preview-cache at a temp folder. Do not undo that.
- Do NOT import or use subprocess, os.system or shutil.rmtree.
- Do not change application code. Only write the file(s) you are asked for.
- Tests must be deterministic, need no network, and finish in under 20 seconds.
- Don't assume anything exists on this machine except C:\\Windows.
- Import application code from the `backend` package (e.g. `from backend.scanner import scan_directory`).
- Prefer many small, clearly named test functions (`def test_...`) and pytest.mark.parametrize.
- If you are confident a failing assertion reveals a REAL BUG in the application, keep that test but
  decorate it with @pytest.mark.xfail(reason="possible bug: <one-line explanation>", strict=True).
  Never use xfail just to hide a test you wrote wrongly.
"""

AGE_HELPER_NOTE = """
To give a file or folder an age, copy this helper into your test file (it sets both the
modified time and the Windows creation time; the app uses the later of the two):

import ctypes, os, sys, time
from ctypes import wintypes

def _set_age_days(path, days):
    ts = time.time() - days * 86400.0
    os.utime(path, (ts, ts))
    if sys.platform == "win32":
        win_epoch_offset = 116444736000000000
        ft_val = int(ts * 10000000) + win_epoch_offset
        ft = wintypes.FILETIME(ft_val & 0xFFFFFFFF, ft_val >> 32)
        handle = ctypes.windll.kernel32.CreateFileW(str(path), 0x0100, 0x07, None, 3, 0x02000000, None)
        if handle != -1:
            try:
                ctypes.windll.kernel32.SetFileTime(handle, ctypes.byref(ft), ctypes.byref(ft), ctypes.byref(ft))
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)

Set ages AFTER writing a file's contents (writing updates the modified time). For a folder,
set the folder's age after creating everything inside it.
"""

TASKS = [
    {
        "id": "T01",
        "title": "Recommendation rule tests",
        "kind": "tests",
        "outputs": ["tests/test_recommender_rules.py"],
        "context": ["backend/recommender.py", "backend/config.py", "backend/scanner.py"],
        "spec": """
Write tests/test_recommender_rules.py covering every cleanup rule in backend/recommender.py.
Build real files in tmp_path, age them with _set_age_days, then run
`analyze_scan(scan_directory(str(tmp_path), cfg), cfg)` with `cfg = CleanupConfig(recursive=True)`
(override thresholds where noted). Look items up by rel_path (normalise backslashes to "/").

Cover at least these cases (expected tier: "safe_to_delete", "review" or "keep"):
1. "movie.mp4.crdownload" aged 2 days -> safe_to_delete, a reason containing "partial download".
2. "fresh.part" aged 0 days -> NOT safe_to_delete (younger than partial_age_hours=24).
3. A 0-byte "blank.txt" aged 2 days -> safe_to_delete with reason "Empty 0-byte file".
4. A 0-byte ".gitkeep" aged 2 days (use include_hidden=True) -> no "Empty 0-byte file" reason.
5. "setup_v1.2.exe" (some bytes) aged 45 days -> safe_to_delete, reason contains "Old installer".
6. "tool.exe" aged 45 days -> review, reason contains "Old executable".
7. "package.msi" aged 45 days -> safe_to_delete.
8. "setup.exe" aged 10 days -> keep.
9. "sdk.zip" aged 10 days next to a non-empty folder "sdk/" -> safe_to_delete, reason contains "Already extracted".
10. "lonely.zip" aged 10 days with no matching folder -> no "Already extracted" reason.
11. "ubuntu.iso" aged 45 days -> review, reason contains "Old disk image".
12. With CleanupConfig(recursive=True, large_file_mb=1), a 2 MB "big.bin" aged 120 days -> review,
    reason contains "Large & stale".
13. "Screenshot 2024-01-01.png" aged 90 days -> review, reason contains "Old screenshot".
14. "app.log" aged 40 days -> review, reason contains "Log".
15. An empty folder "empty_dir" aged 30 days -> review, reason contains "Empty folder".
16. Grace period: with CleanupConfig(recursive=True, log_size_mb=1), a 2 MB "recent.log" aged 2 days
    -> keep, and its reason mentions "Recent".
17. Summary consistency: summary["safe_delete_count"] equals the number of items with tier
    safe_to_delete, and the sum of category_breakdown size_bytes equals summary["total_size_bytes"].
""",
    },
    {
        "id": "T02",
        "title": "Cleaner / organize / delete tests",
        "kind": "tests",
        "outputs": ["tests/test_cleaner_extra.py"],
        "context": ["backend/cleaner.py", "backend/scanner.py", "backend/categorizer.py"],
        "spec": """
Write tests/test_cleaner_extra.py for backend/cleaner.py. Always pass history_path=tmp_path/"history.json"
where the function accepts it. Category strings come from backend.categorizer (e.g. CATEGORY_DOCUMENTS).

plan_organize:
- top-level "a.txt" (Documents) and "b.png" (Images) are planned into "_Documents" and "_Images".
- a file inside a subfolder ("sub/c.txt") is skipped (reason mentions "subfolder").
- a folder path is skipped; a file with category CATEGORY_TEMP is skipped (not auto-organized).
- a file already inside "_Documents/" is skipped.
- if "_Documents/a.txt" already exists, the plan's destination for top-level "a.txt" is "a (1).txt".
- a path outside the root is skipped.
execute_organize:
- moves the files, never overwrites an existing destination, and writes one "organize" history record.
delete_items:
- deletes a temp file inside root (conftest's fake send2trash really removes temp files) and reports
  deleted_count, reclaimed_bytes equal to the file size, and a "recycle_bin" history record.
- a path outside the root and the root folder itself are reported in "failed", not deleted.
- a missing file is reported as failed ("no longer exists").
- duplicate paths in the request are only processed once.
- a folder is measured recursively (reclaimed_bytes equals the total size of files inside it).
History:
- calling delete_items repeatedly keeps get_history(history_path) newest-first and the file never
  holds more than 200 records (you may call cleaner._append_history directly 205 times).
""",
    },
    {
        "id": "T03",
        "title": "Protected paths and quick folders tests",
        "kind": "tests",
        "outputs": ["tests/test_config_extra.py"],
        "context": ["backend/config.py"],
        "spec": """
Write tests/test_config_extra.py for backend/config.py.
is_protected_path (pass pathlib.Path objects):
- "C:\\\\" and "D:\\\\" drive roots -> True.
- C:\\Windows, C:\\Windows\\System32 and lowercase c:\\windows\\system32 -> True.
- the Program Files folder from os.environ["ProgramFiles"] -> True.
- a sibling with a longer name such as C:\\Windows2 (it doesn't need to exist) -> False
  (protection must not be a plain string-prefix match).
- tmp_path and a subfolder of it -> False.
- any folder named "$Recycle.Bin" or "System Volume Information" (create one inside tmp_path) -> True.
get_quick_folders (use monkeypatch.setattr(Path, "home", lambda: tmp_path) and monkeypatch.setenv("TEMP", ...)):
- creates tmp_path/"Downloads" and tmp_path/"Desktop" -> labels "Downloads" and "Desktop" are present
  with those paths; "Documents" (not created) is absent.
- TEMP pointing at an existing temp folder -> "User Temp" present.
- TEMP pointing at the same folder as Downloads -> that path appears only once.
- do NOT assert the total length of the list (C:\\download may or may not exist on this machine).
CleanupConfig:
- defaults (installer_age_days=30, grace_period_days=7, recursive False, include_duplicates True)
  and to_dict() round-trips into CleanupConfig(**d).
""",
    },
    {
        "id": "T04",
        "title": "Scanner tests",
        "kind": "tests",
        "outputs": ["tests/test_scanner_extra.py"],
        "context": ["backend/scanner.py", "backend/config.py"],
        "spec": """
Write tests/test_scanner_extra.py for backend/scanner.py.
validate_scan_path:
- "" and "   " raise ValueError; a missing folder raises ValueError; a file (not folder) raises ValueError;
  "C:\\\\Windows" raises ValueError (protected); tmp_path returns the resolved Path.
scan_directory with a tree: a.txt (10 bytes), B.PDF (20 bytes), sub/c.txt (30 bytes), sub/deeper/d.txt (40 bytes),
.hidden.txt (5 bytes), emptydir/.
- recursive=True: files a.txt, B.PDF, sub/c.txt, sub/deeper/d.txt are listed with correct sizes, rel_path uses the
  subfolder (compare with "/" after replacing backslashes), extension is lowercase (".pdf"), depth increases with nesting.
- recursive=True lists "sub", "sub/deeper" and "emptydir" in result.folders; emptydir has is_empty True.
- include_hidden=False excludes .hidden.txt; include_hidden=True includes it.
- recursive=False: top-level folders appear as single items with is_dir True, size_bytes equal to the
  total of files inside (sub = 70), child_file_count 2 and child_dir_count 1; nested files are not listed.
- every item has age_days >= 0 and effective_ts == max(created_ts, modified_ts).
- result.root_path equals str(tmp_path.resolve()).
""",
    },
    {
        "id": "T05",
        "title": "Duplicate detection tests",
        "kind": "tests",
        "outputs": ["tests/test_duplicates_extra.py"],
        "context": ["backend/recommender.py", "backend/scanner.py"],
        "spec": """
Write tests/test_duplicates_extra.py for duplicate detection in backend/recommender.py.
Use scan_directory(str(tmp_path), CleanupConfig(recursive=True)) and detect_exact_duplicates(result.items),
and analyze_scan where noted.
- three identical files "report.pdf", "report (1).pdf", "Copy of report.pdf" -> one group, canonical is
  "report.pdf" (the name without a copy suffix), duplicate_count 2, reclaimable_bytes == 2 * size.
- two 0-byte files are never grouped.
- same size, different content -> not grouped.
- groups are sorted by reclaimable_bytes, largest first (make two groups of different sizes).
- in analyze_scan output, each duplicate copy has tier "safe_to_delete", duplicate_of equal to the canonical
  rel_path and a reason starting "Exact duplicate of"; the canonical file has duplicate_of None.
- with CleanupConfig(recursive=True, include_duplicates=False) analyze_scan returns duplicate_groups == [] and
  no reason starts with "Exact duplicate".
- parametrized tests of recommender._has_copy_suffix: True for "file (1)", "file - Copy", "file_copy2",
  "Copy of file"; False for "file", "copycat", "report 2024".
""",
    },
    {
        "id": "T06",
        "title": "API endpoint tests",
        "kind": "tests",
        "outputs": ["tests/test_api_extra.py"],
        "context": ["backend/main.py"],
        "spec": """
Write tests/test_api_extra.py using `from fastapi.testclient import TestClient` and
`client = TestClient(create_app())` (from backend.main import create_app).
- GET /api/health -> 200 {"status": "ok"}.
- GET /api/presets -> 200, has "presets" (list) and "default_config" with recursive True.
- GET / -> 200 and the HTML contains "<title>Sapu PC</title>".
- POST /api/scan {"path": str(tmp_path)} with a couple of files -> 200, root_path matches, items listed,
  summary.total_files correct.
- POST /api/scan for a missing folder -> 400; for "C:\\\\Windows" -> 400.
- POST /api/scan with a config payload where installer_age_days=0 -> 422 (validation; ge=1).
- POST /api/delete with "paths": [] -> 400.
- POST /api/delete with a temp file inside tmp_path -> 200, deleted_count 1, and the file is gone.
- POST /api/organize/preview for a top-level "a.txt" with category "Documents" -> move_count 1.
- GET /api/preview/info for a file outside root_path -> 400.
- GET /api/preview/info for a small .txt file -> 200 with kind "text".
- POST /api/reveal with a path that doesn't exist -> 400.
- POST /api/open-file with a path outside root_path -> 400.
- GET /api/history -> 200 with a "records" list.
Never call /api/browse-folder.
""",
    },
    {
        "id": "T07",
        "title": "Categorizer tests",
        "kind": "tests",
        "outputs": ["tests/test_categorizer_extra.py"],
        "context": ["backend/categorizer.py", "backend/scanner.py"],
        "spec": """
Write tests/test_categorizer_extra.py. Build ScannedItem objects directly with a small helper
(name, is_dir=False, extension derived as the lowercase suffix) - no files needed.
- parametrize over every (extension, category) pair in EXTENSION_MAP and check categorize_item.
- folders -> CATEGORY_FOLDERS regardless of name.
- "~$report.docx", "Thumbs.db", "desktop.ini", ".DS_Store" -> CATEGORY_TEMP.
- unknown extension ".xyz" and a file with no extension -> CATEGORY_OTHER.
- ALL_CATEGORIES has no duplicates and contains every value of EXTENSION_MAP plus CATEGORY_FOLDERS and CATEGORY_OTHER.
- every EXTENSION_MAP key starts with "." and is lowercase.
""",
    },
    {
        "id": "T08",
        "title": "Previewer tests",
        "kind": "tests",
        "outputs": ["tests/test_previewer_extra.py"],
        "context": ["backend/previewer.py"],
        "spec": """
Write tests/test_previewer_extra.py for backend/previewer.py.
- parametrized classify_preview_kind for .jpg/.png (image), .mp4/.mkv (video), .mp3 (audio), .pdf (pdf),
  .docx/.doc (word), .pptx (ppt), .txt/.json (text), .zip (whatever the code returns for unsupported files -
  read the code) using Path objects.
- guess_mime returns "video/mp4" for .mp4 and "application/pdf" for .pdf.
- resolve_preview_target: a file inside root returns its resolved Path; a file outside root raises (check which
  exception the code raises); a folder raises.
- get_preview_metadata for a small .txt returns kind "text" and a snippet containing the text; for a text file
  larger than the snippet limit, truncated is True.
- render_first_page on a .docx made with python-docx (`import docx; d = docx.Document(); d.add_paragraph("Hello"); d.save(p)`)
  with allow_com=False and cache_dir=tmp_path/"cache" returns bytes starting with b"\\x89PNG"; calling it a second
  time returns the same bytes (served from cache) and the cache folder contains a .png and a .meta.json.
- render_first_page on a .txt raises fastapi.HTTPException with status_code 400.
""",
    },
    {
        "id": "T09",
        "title": "Cross-platform helper module (draft, not wired in)",
        "kind": "module",
        "outputs": ["backend/platform_ops.py", "tests/test_platform_ops.py"],
        "context": ["backend/config.py", "backend/main.py"],
        "allow_in_outputs": {"backend/platform_ops.py": ["subprocess"]},
        "spec": """
Write TWO files.

1) backend/platform_ops.py - a new, self-contained module (do not edit other files) that isolates OS-specific
operations so the app can later run on Windows, macOS and Linux. Every function takes an optional
`platform: str | None = None` argument (defaults to sys.platform; values "win32", "darwin", "linux").
- protected_paths(platform=None, env=None) -> list[str]: OS folders that must never be scanned or cleaned.
  win32: SystemRoot, ProgramFiles, ProgramFiles(x86), ProgramData from `env` (default os.environ, with
  C:\\Windows etc. fallbacks) plus C:\\$Recycle.Bin, C:\\System Volume Information, C:\\Recovery.
  darwin: /System, /Library, /Applications, /usr, /bin, /sbin, /private, /cores, /Volumes.
  linux: /bin, /boot, /dev, /etc, /lib, /lib64, /proc, /root, /run, /sbin, /sys, /usr, /var.
- quick_folder_candidates(home: Path, platform=None, env=None) -> list[tuple[str, Path]]: (label, path) pairs,
  not filtered for existence. All platforms: Downloads, Desktop, Documents under home.
  win32 also: ("C:\\download", Path(r"C:\\download")), ("C:\\Downloads", Path(r"C:\\Downloads")) and
  ("User Temp", Path(env["TEMP"])) when TEMP is set.
- open_command(path: str, platform=None) -> list[str] | None: the command that opens a file with its default app.
  darwin: ["open", path]; linux: ["xdg-open", path]; win32: None (Windows uses os.startfile instead).
- reveal_command(path: str, platform=None) -> list[str]: the command that shows a file selected in the file manager.
  win32: ["explorer", "/select,", path]; darwin: ["open", "-R", path]; linux: ["xdg-open", <parent folder>].
- open_path(path, platform=None, runner=None) and reveal_path(path, platform=None, runner=None): run the commands.
  `runner` defaults to subprocess.Popen and is injectable for tests. open_path on win32 calls os.startfile
  (look it up at call time via `os.startfile`).
Use type hints and short docstrings. Only stdlib imports.

2) tests/test_platform_ops.py - tests for every function on all three platform values, using a fake runner that
records the command, an explicit env dict, and monkeypatch for os.startfile (use raising=False). Never launch a
real process.
""",
    },
    {
        "id": "T10",
        "title": "Cleanup rules spec for the Android port",
        "kind": "doc",
        "outputs": ["docs/CLEANUP_RULES.md"],
        "context": ["backend/recommender.py", "backend/categorizer.py", "backend/config.py"],
        "spec": """
Write docs/CLEANUP_RULES.md: a precise, language-neutral specification of how the app categorizes files
and decides each item's tier (safe_to_delete / review / keep), so the rules can be re-implemented in Kotlin
for an Android version and produce identical results.
Include: every category with its extensions and special names; every rule with its exact condition,
threshold setting name and default value, and the reason text produced; how duplicates are detected
(the three stages) and how the canonical copy is chosen; the tier-assignment order including the grace
period; how age is computed (effective timestamp); and a table of all configurable settings with defaults.
Add a short "Android notes" section listing which rules depend on Windows-only concepts.
Be exact - copy thresholds and regular expressions from the code. Markdown only, no code changes.
Output it as `### FILE: docs/CLEANUP_RULES.md` followed by one ```markdown fenced block.
""",
    },
]
