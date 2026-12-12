#!/usr/bin/env python3
"""Borderlands 2 save permission manager for Windows and Linux/Steam/Proton."""

import argparse
import os
import re
import stat
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from save_reader import SaveFormatError, read_save

APP_ID = "49520"
SAVE_SUBPATH = Path("My Games/Borderlands 2/WillowGame/SaveData")


def steam_libraries():
    """Discover standard Steam installations and configured Steam libraries."""
    home = Path.home()
    roots = (
        home / ".local/share/Steam",
        home / ".steam/steam",
        home / ".steam/root",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    )
    libraries = set()
    for root in roots:
        if not root.is_dir():
            continue
        libraries.add(root.resolve())
        try:
            text = (root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        # Modern VDF uses a "path" key inside each library entry.
        for value in re.findall(r'"path"\s+"((?:\\.|[^"\\])*)"', text):
            value = value.replace("\\\\", "\\").replace('\\"', '"')
            candidate = Path(value).expanduser()
            if candidate.is_absolute() and candidate.is_dir():
                libraries.add(candidate.resolve())
    return sorted(libraries)


def windows_documents():
    """Resolve the current user's Documents folder, including redirection."""
    import ctypes
    from ctypes import wintypes
    from uuid import UUID

    # FOLDERID_Documents; UUID bytes_le matches the Windows GUID layout.
    folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(
        UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7").bytes_le
    )
    result = ctypes.c_void_p()
    try:
        get_folder = ctypes.windll.shell32.SHGetKnownFolderPath
        get_folder.argtypes = (
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_void_p),
        )
        get_folder.restype = ctypes.c_long
        free = ctypes.windll.ole32.CoTaskMemFree
        free.argtypes = (ctypes.c_void_p,)
        free.restype = None
        try:
            if (
                get_folder(ctypes.byref(folder_id), 0, None, ctypes.byref(result)) == 0
                and result.value
            ):
                return Path(ctypes.wstring_at(result.value))
        finally:
            if result.value:
                free(result)
    except (OSError, AttributeError):
        pass
    return Path.home() / "Documents"


def discover_save_roots():
    if os.name == "nt":
        candidate = windows_documents() / SAVE_SUBPATH
        return [candidate.resolve()] if candidate.is_dir() else []

    roots = set()
    for library in steam_libraries():
        users = library / "steamapps/compatdata" / APP_ID / "pfx/drive_c/users"
        # Proton normally uses steamuser, but also handle other prefix users.
        for user in users.glob("*"):
            for docs in ("Documents", "My Documents"):
                candidate = user / docs / SAVE_SUBPATH
                if candidate.is_dir():
                    roots.add(candidate.resolve())
    return sorted(roots)


def list_saves(roots):
    """Find .sav files in each SaveData root or selected account directory."""
    result = set()
    for root in roots:
        for folder in [root, *[p for p in root.iterdir() if p.is_dir()]]:
            for path in folder.iterdir():
                if (
                    path.suffix.lower() == ".sav"
                    and not path.is_symlink()
                    and path.is_file()
                ):
                    result.add(path.resolve())
    return sorted(result, key=lambda p: (p.name.casefold(), str(p)))


def read_only(path):
    """Check the owner write bit (also reflects the Windows read-only attribute)."""
    return not bool(path.stat().st_mode & stat.S_IWUSR)


def set_read_only(path, enabled):
    """Change only write permission bits, never the save data.

    Protect: clear all write bits. Unprotect: enable owner write only.
    Existing read/execute bits are preserved; group/other write bits are not added.
    """
    if os.name == "nt":
        # Windows chmod maps the write bit to FILE_ATTRIBUTE_READONLY.
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or path.is_symlink():
            raise OSError("Not a regular save file")
        mode = stat.S_IMODE(info.st_mode)
        target = (mode & ~stat.S_IWRITE) if enabled else (mode | stat.S_IWRITE)
        if target != mode:
            os.chmod(path, target)
        if read_only(path) != enabled:
            raise OSError("Filesystem did not apply the requested permission")
        return

    # Use an open descriptor to avoid chmod following a replaced symlink.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("Not a regular save file")
        mode = stat.S_IMODE(info.st_mode)
        target = (mode & ~0o222) if enabled else (mode | stat.S_IWUSR)
        if target != mode:
            os.fchmod(fd, target)
        if bool(os.fstat(fd).st_mode & stat.S_IWUSR) == enabled:
            raise OSError("Filesystem did not apply the requested permission")
    finally:
        os.close(fd)
    if read_only(path) != enabled:
        raise OSError(
            "Save was replaced or its permissions changed during the operation"
        )


class SaveManager:
    COLUMNS = ("file", "name", "class", "level", "readonly")

    def __init__(self, root, paths):
        self.root = root
        self.paths = paths
        self.rows = {}
        self.errors = {}
        self.cache = {}
        self.sort_column = "file"
        self.sort_reverse = False
        root.title("Borderlands 2 - Save Manager")
        root.geometry("850x450")
        root.minsize(650, 280)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        top = ttk.Frame(root, padding=(10, 10, 10, 4))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)
        self.location = tk.StringVar()
        ttk.Label(top, textvariable=self.location, wraplength=620).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Button(top, text="Browse...", command=self.browse).grid(
            row=0, column=1, padx=(8, 0)
        )
        table = ttk.Frame(root, padding=(10, 4))
        table.grid(row=1, column=0, sticky="nsew")
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            table, columns=self.COLUMNS, show="headings", selectmode="extended"
        )
        for column, label, width, anchor in zip(
            self.COLUMNS,
            ("Save File", "Character Name", "Class", "Level", "Read-Only"),
            (180, 235, 160, 75, 95),
            ("w", "w", "w", "center", "center"),
        ):
            self.tree.heading(column, text=label, command=lambda c=column: self.sort(c))
            self.tree.column(
                column,
                width=width,
                minwidth=55,
                anchor=anchor,
                stretch=column in ("file", "name", "class"),
            )
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self.selection_changed)
        self.tree.bind("<Double-1>", self.show_error)
        self.tree.bind("<Control-a>", self.select_all)
        self.tree.bind("<Control-A>", self.select_all)
        buttons = ttk.Frame(root, padding=(10, 6))
        buttons.grid(row=2, column=0, sticky="ew")
        self.protect = ttk.Button(
            buttons, text="Set Read-Only", command=lambda: self.change(True)
        )
        self.protect.pack(side="left", padx=(0, 6))
        self.unprotect = ttk.Button(
            buttons, text="Set Writable", command=lambda: self.change(False)
        )
        self.unprotect.pack(side="left", padx=(0, 6))
        ttk.Button(
            buttons, text="Refresh", command=lambda: self.refresh(force=True)
        ).pack(side="left")
        ttk.Button(buttons, text="Exit", command=root.destroy).pack(side="right")
        self.status = tk.StringVar()
        ttk.Label(root, textvariable=self.status, padding=(10, 0, 10, 8)).grid(
            row=3, column=0, sticky="w"
        )
        root.bind("<F5>", lambda event: self.refresh(force=True))
        self.refresh()

    def browse(self):
        folder = filedialog.askdirectory(
            parent=self.root,
            title="Select BL2 SaveData or account folder",
            initialdir=str(self.paths[0] if self.paths else Path.home()),
        )
        if folder:
            self.paths = [Path(folder).resolve()]
            self.refresh(force=True)

    def refresh(self, force=False):
        selected_paths = {self.rows[i] for i in self.tree.selection() if i in self.rows}
        self.location.set(
            str(self.paths[0])
            if len(self.paths) == 1
            else f"{len(self.paths)} SaveData directories detected"
            if self.paths
            else "No SaveData directory detected. Select a folder with Browse."
        )
        try:
            paths = list_saves(self.paths)
        except OSError as exc:
            messagebox.showerror("Refresh failed", str(exc), parent=self.root)
            return
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        self.errors.clear()
        next_cache = {}
        counts = {}
        for path in paths:
            counts[path.name.casefold()] = counts.get(path.name.casefold(), 0) + 1
        for path in paths:
            file_label = path.name
            if counts[path.name.casefold()] > 1:
                file_label = f"{path.parent.name}/{path.name}"
                if (
                    sum(
                        p.parent.name == path.parent.name
                        and p.name.casefold() == path.name.casefold()
                        for p in paths
                    )
                    > 1
                ):
                    file_label = str(path)
            character = None
            error = None
            state = "Unknown"
            try:
                info = path.stat()
                state = "No" if info.st_mode & stat.S_IWUSR else "Yes"
                signature = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
                cached = self.cache.get(path)
                if not force and cached and cached[0] == signature:
                    character = cached[1]
                else:
                    character = read_save(path)
                next_cache[path] = (signature, character)
            except (OSError, SaveFormatError) as exc:
                error = str(exc)
            values = (
                file_label,
                character.name if character else "(Read error)",
                character.character_class if character else "",
                character.level if character else "",
                state,
            )
            row = self.tree.insert("", "end", values=values)
            self.rows[row] = path
            if error:
                self.errors[row] = error
            if path in selected_paths:
                self.tree.selection_add(row)
        self.cache = next_cache
        self.apply_sort()
        self.selection_changed()

    def sort(self, column):
        self.sort_reverse = (
            not self.sort_reverse if self.sort_column == column else False
        )
        self.sort_column = column
        self.apply_sort()

    def apply_sort(self):
        def key(row):
            value = self.tree.set(row, self.sort_column)
            if self.sort_column == "level":
                return int(value) if value.isdigit() else -1
            return value.casefold()

        for index, row in enumerate(
            sorted(self.tree.get_children(), key=key, reverse=self.sort_reverse)
        ):
            self.tree.move(row, "", index)

    def select_all(self, event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def selection_changed(self, event=None):
        selected = self.tree.selection()
        for button in (self.protect, self.unprotect):
            button.state(["!disabled"] if selected else ["disabled"])
        status = f"{len(self.rows)} save(s) | {len(selected)} selected"
        if self.errors:
            status += f" | {len(self.errors)} read error(s) - double-click for details"
        self.status.set(status)

    def show_error(self, event):
        row = self.tree.identify_row(event.y)
        if row in self.errors:
            messagebox.showerror(
                "Save read error",
                f"{self.rows[row]}\n\n{self.errors[row]}",
                parent=self.root,
            )

    def change(self, enabled):
        failures = []
        for row in self.tree.selection():
            path = self.rows[row]
            try:
                set_read_only(path, enabled)
            except OSError as exc:
                failures.append(f"{path}: {exc}")
        self.refresh()
        if failures:
            messagebox.showerror(
                "Permission change failed", "\n".join(failures), parent=self.root
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--save-dir",
        type=Path,
        help="Override the automatically detected save directory",
    )
    args = parser.parse_args()
    if args.save_dir is not None:
        folder = args.save_dir.expanduser().resolve()
        if not folder.is_dir():
            parser.error(f"Not a directory: {folder}")
        paths = [folder]
    else:
        paths = discover_save_roots()
    root = tk.Tk()
    SaveManager(root, paths)
    root.mainloop()


if __name__ == "__main__":
    main()
