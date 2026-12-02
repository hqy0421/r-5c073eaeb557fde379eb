"""Tk workbench for reviewing, signing and releasing imposed signatures."""

import argparse
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .imposition import Stock, trim_fits
from .job import Job
from .manuscript import Page
from .output import export_job, preflight
from .proofs import fingerprint
from .reading import BLANK, folded_leaves

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
INK = "#23352d"
PAPER = "#fffdf7"
WASH = "#e6eee7"
BAND = "#355c4d"
FAULT = "#9e3f22"
OK = "#2f6b46"


class Workbench:
    def __init__(self, root, path, job):
        self.root, self.path, self.job = root, path, job
        self.archived = None
        self.dirty = False
        self.signature = tk.IntVar(value=1)
        self.sheet = tk.IntVar(value=1)
        self.mode = tk.StringVar(value="Front")
        self.status = tk.StringVar()
        self.caption = tk.StringVar()

        root.geometry("1110x720")
        root.minsize(870, 500)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.configure("Title.TLabel", font=("TkDefaultFont", 17, "bold"))

        commands = ttk.Frame(root, padding=(12, 10))
        commands.pack(fill="x")
        for title, command in (
            ("Open project", self.open_project), ("Save as", self.save),
            ("Paper & fold", self.configure), ("Read folded proof", self.read_folded),
            ("Sign signature", self.sign), ("Reading log", self.show_readings),
            ("Proof history", self.show_history), ("Preflight", self.inspect),
            ("Export press package", self.export),
        ):
            ttk.Button(commands, text=title, command=lambda action=command: self.run(action)).pack(side="left", padx=(0, 4))

        body = ttk.Panedwindow(root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=12)
        rail, workspace = ttk.Frame(body, padding=(0, 8, 8, 8)), ttk.Frame(body, padding=(8, 8, 0, 8))
        body.add(rail, weight=0)
        body.add(workspace, weight=1)

        ttk.Label(rail, text="Approved manuscript", style="Title.TLabel").pack(anchor="w", pady=(0, 8))
        listing = ttk.Frame(rail)
        listing.pack(fill="both", expand=True)
        self.pages = ttk.Treeview(listing, columns=("position", "title", "revision"), show="headings", selectmode="browse")
        for column, label, width in (("position", "Page", 52), ("title", "Artwork", 188), ("revision", "Rev", 54)):
            self.pages.heading(column, text=label)
            self.pages.column(column, width=width, minwidth=40, stretch=column == "title")
        page_scroll = ttk.Scrollbar(listing, orient="vertical", command=self.pages.yview)
        self.pages.configure(yscrollcommand=page_scroll.set)
        self.pages.pack(side="left", fill="both", expand=True)
        page_scroll.pack(side="right", fill="y")
        self.pages.bind("<<TreeviewSelect>>", self.page_selected)
        ttk.Button(rail, text="Replace selected page", command=lambda: self.run(self.replace)).pack(fill="x", pady=(8, 0))

        ttk.Label(workspace, textvariable=self.caption, style="Title.TLabel").pack(anchor="w", pady=(0, 8))
        selectors = ttk.Frame(workspace)
        selectors.pack(fill="x")
        ttk.Label(selectors, text="Signature").pack(side="left")
        self.signature_box = ttk.Combobox(selectors, textvariable=self.signature, width=4, state="readonly")
        self.signature_box.pack(side="left", padx=(4, 12))
        self.signature_box.bind("<<ComboboxSelected>>", self.select_signature)
        ttk.Label(selectors, text="Sheet").pack(side="left")
        self.sheet_box = ttk.Combobox(selectors, textvariable=self.sheet, width=4, state="readonly")
        self.sheet_box.pack(side="left", padx=(4, 12))
        self.sheet_box.bind("<<ComboboxSelected>>", self.draw)
        for mode in ("Front", "Back", "Folded"):
            ttk.Radiobutton(selectors, text=mode, variable=self.mode, value=mode, command=self.draw).pack(side="left")
        ttk.Button(selectors, text="Current layout", command=self.show_current).pack(side="right")

        self.canvas = tk.Canvas(workspace, background=WASH, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, pady=(10, 0))
        self.canvas.bind("<Configure>", self.draw)
        ttk.Label(root, textvariable=self.status, padding=(12, 8)).pack(fill="x")
        self.refresh()

    def run(self, action):
        try:
            action()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("FolioImpose", str(exc), parent=self.root)

    def confirm_discard(self):
        return not self.dirty or messagebox.askyesno(
            "Unsaved project", "Discard unsaved project changes?", parent=self.root
        )

    def close(self):
        if self.confirm_discard():
            self.root.destroy()

    def open_project(self):
        if not self.confirm_discard():
            return
        selected = filedialog.askopenfilename(parent=self.root, filetypes=[("FolioImpose project", "*.json")])
        if selected:
            job = Job.read(selected)
            self.job, self.path = job, Path(selected)
            self.archived, self.dirty = None, False
            self.pages.selection_remove(*self.pages.selection())
            self.signature.set(1)
            self.sheet.set(1)
            self.refresh()

    def save(self):
        selected = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".json", initialfile=self.path.name,
            filetypes=[("FolioImpose project", "*.json")],
        )
        if selected:
            self.job.save(selected)
            self.path, self.dirty = Path(selected), False
            self.refresh()

    def require_current(self):
        if self.archived is not None:
            raise ValueError("Switch to Current layout to change or export the project")

    def replace(self):
        self.require_current()
        selected = self.pages.selection()
        if not selected:
            raise ValueError("Select a logical page first")
        path = filedialog.askopenfilename(
            parent=self.root, initialdir=SAMPLES, filetypes=[("Approved page", "*.json")]
        )
        if path:
            page = Page.read(json.loads(Path(path).read_text(encoding="utf-8-sig")))
            self.job.replace_page(selected[0], page)
            self.dirty = True
            self.refresh()
            self.pages.selection_set(page.id)

    def configure(self):
        self.require_current()
        dialog = tk.Toplevel(self.root)
        dialog.title("Paper and fold")
        dialog.transient(self.root)
        dialog.grab_set()
        values = {}
        for i, (field, label, value) in enumerate((
            ("name", "Stock name", self.job.stock.name),
            ("width", "Width (mm)", self.job.stock.width),
            ("height", "Height (mm)", self.job.stock.height),
            ("margin", "Edge allowance (mm)", self.job.stock.margin),
            ("turn", "Turnover", self.job.stock.turn),
            ("capacity", "Pages per signature", self.job.capacity),
        )):
            ttk.Label(dialog, text=label, padding=(12, 6)).grid(row=i, column=0, sticky="w")
            values[field] = tk.StringVar(value=value)
            if field in ("turn", "capacity"):
                options = ("long", "short") if field == "turn" else (4, 8, 12, 16)
                widget = ttk.Combobox(dialog, textvariable=values[field], values=options, state="readonly")
            else:
                widget = ttk.Entry(dialog, textvariable=values[field])
            widget.grid(row=i, column=1, padx=(0, 12), sticky="ew")

        def apply():
            try:
                stock = Stock.read({
                    key: int(values[key].get()) if key in ("width", "height", "margin") else values[key].get()
                    for key in ("name", "width", "height", "margin", "turn")
                })
                self.job.configure(stock, int(values["capacity"].get()))
            except ValueError as exc:
                messagebox.showerror("Paper and fold", str(exc), parent=dialog)
                return
            self.dirty = True
            dialog.destroy()
            self.refresh()

        ttk.Button(dialog, text="Reimpose", command=apply).grid(row=len(values), column=1, padx=12, pady=12, sticky="e")
        dialog.bind("<Escape>", lambda _: dialog.destroy())

    def sign(self):
        self.require_current()
        signature = self.job.layout[self.signature.get() - 1]
        reading = self.job.latest_reading(signature)
        if reading is None or not reading.complete:
            messagebox.showwarning(
                "Sign proof",
                "Read the hand-folded proof leaf by leaf in the folded view before signing.",
                parent=self.root,
            )
            return
        signer = simpledialog.askstring("Sign proof", "Proofreader name", parent=self.root)
        if signer is not None and signer.strip():
            self.job.sign(self.signature.get(), signer.strip())
            self.dirty = True
            self.refresh()

    def read_folded(self):
        self.require_current()
        number = self.signature.get()
        signature = self.job.layout[number - 1]
        prior = self.job.latest_reading(signature)
        reader = simpledialog.askstring(
            "Read folded proof",
            "Proofreader name",
            parent=self.root,
            initialvalue=prior.reader if prior is not None else "",
        )
        if reader is None:
            return
        if not reader.strip():
            raise ValueError("A proofreader name is required")
        session = self.job.begin_reading(number, reader.strip())
        ReadingDialog(self.root, self, signature, session)

    def commit_reading(self, session):
        self.job.commit_reading(session)
        self.dirty = True
        self.refresh()

    def show_readings(self):
        if not self.job.readings:
            messagebox.showinfo("Reading log", "No folded-sheet readings have been recorded.", parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Reading log")
        dialog.transient(self.root)
        rows = tk.Listbox(dialog, width=96, height=min(len(self.job.readings), 12), exportselection=False)
        rows.pack(fill="both", expand=True, padx=12, pady=12)
        readings = tuple(reversed(self.job.readings))
        for index, item in enumerate(readings):
            if item.complete:
                state = "complete"
            elif item.break_ is not None:
                state = f"break at leaf {item.break_.leaf} · {item.break_.reason}"
            else:
                state = f"{len(item.observations)}/{item.capacity} leaves"
            current_digest = self.job.layout[item.signature_number - 1]
            live = "current proof" if item.digest == fingerprint(current_digest) else "superseded proof"
            rows.insert("end", f"Signature {item.signature_number}  |  {item.reader}  |  {state}  |  {live}")
            if not item.complete:
                rows.itemconfig(index, foreground=FAULT)
        rows.selection_set(0)

        def choose(_=None):
            selected = rows.curselection()
            if selected:
                ReadingDetail(dialog, readings[selected[0]])

        rows.bind("<Double-Button-1>", choose)
        rows.bind("<Return>", choose)
        ttk.Button(dialog, text="Open selected reading", command=choose).pack(anchor="e", padx=12, pady=(0, 12))

    def show_history(self):
        if not self.job.history:
            messagebox.showinfo("Proof history", "This project has no signed proofs.", parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Proof history")
        dialog.transient(self.root)
        rows = tk.Listbox(dialog, width=72, height=min(len(self.job.history), 12), exportselection=False)
        rows.pack(fill="both", expand=True, padx=12, pady=12)
        history = tuple(reversed(self.job.history))
        for approval in history:
            layout = approval.signature
            reading = "folded reading on file" if approval.reading is not None else "no folded reading"
            rows.insert(
                "end",
                f"Signature {layout.number}  |  {approval.signer}  |  {layout.stock.name}  |  "
                f"{approval.digest[:12]}  |  {reading}",
            )
        rows.selection_set(0)

        def choose(_=None):
            selected = rows.curselection()
            if selected:
                self.archived = history[selected[0]]
                self.signature.set(self.archived.signature.number)
                self.sheet.set(1)
                dialog.destroy()
                self.refresh()

        def view_reading():
            selected = rows.curselection()
            if selected:
                approval = history[selected[0]]
                if approval.reading is None:
                    messagebox.showinfo("Folded reading", "This older proof has no folded reading evidence.", parent=dialog)
                else:
                    ReadingDetail(dialog, approval.reading)

        rows.bind("<Double-Button-1>", choose)
        rows.bind("<Return>", choose)
        buttons = ttk.Frame(dialog)
        buttons.pack(fill="x", padx=12, pady=(0, 12))
        ttk.Button(buttons, text="Open folded reading", command=view_reading).pack(side="left")
        ttk.Button(buttons, text="Review selected proof", command=choose).pack(side="right")

    def show_current(self):
        self.archived = None
        self.refresh()

    def inspect(self):
        self.require_current()
        issues = preflight(self.job)
        if not issues:
            messagebox.showinfo("Preflight", "All signatures are signed and fit the stock.", parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Preflight findings")
        rows = tk.Listbox(dialog, width=86, height=min(14, len(issues)), exportselection=False)
        rows.pack(fill="both", expand=True, padx=12, pady=12)
        for issue in issues:
            rows.insert("end", f"Signature {issue.signature}  |  {issue.message}")

        def focus(_):
            selection = rows.curselection()
            if selection:
                self.signature.set(issues[selection[0]].signature)
                self.select_signature()
                dialog.destroy()

        rows.bind("<Double-Button-1>", focus)
        rows.bind("<Return>", focus)

    def export(self):
        self.require_current()
        if preflight(self.job):
            self.inspect()
            return
        selected = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".zip", filetypes=[("Press package", "*.zip")]
        )
        if selected:
            path = export_job(self.job, selected)
            self.status.set(f"Exported {path.name}")

    def current_signature(self):
        if self.archived is not None:
            return self.archived.signature
        return self.job.layout[self.signature.get() - 1]

    def refresh(self):
        self.root.title(f"FolioImpose   |   {self.job.name}{' *' if self.dirty else ''}")
        if self.archived:
            archived_pages = [(slot.number, slot.page) for slot in self.archived.signature.slots if slot.page]
            display_pages = archived_pages
            allowed = (self.archived.signature.number,)
        else:
            display_pages = list(enumerate(self.job.pages, 1))
            allowed = tuple(item.number for item in self.job.layout)
        self.signature_box.configure(values=allowed)
        if self.signature.get() not in allowed:
            self.signature.set(allowed[0])
        children = self.pages.get_children()
        desired = tuple(page.id for _, page in display_pages)
        if children != desired:
            if children:
                self.pages.delete(*children)
            for page_id in desired:
                self.pages.insert("", "end", iid=page_id)
        for position, page in display_pages:
            self.pages.item(page.id, values=(position, page.title, page.revision))
        self.update_sheet_options()
        self.draw()

    def update_sheet_options(self):
        sheets = tuple(sheet.number for sheet in self.current_signature().sheets)
        self.sheet_box.configure(values=sheets)
        if self.sheet.get() not in sheets:
            self.sheet.set(1)

    def select_signature(self, _=None):
        self.sheet.set(1)
        self.update_sheet_options()
        self.draw()

    def page_selected(self, _):
        selected = self.pages.selection()
        if selected and self.archived is None:
            page_number = int(self.pages.item(selected[0], "values")[0])
            self.signature.set((page_number - 1) // self.job.capacity + 1)
            signature = self.current_signature()
            for sheet in signature.sheets:
                for mode, placements in (("Front", sheet.front), ("Back", sheet.back)):
                    if any(p.slot.page is not None and p.slot.page.id == selected[0] for p in placements):
                        self.sheet.set(sheet.number)
                        if self.mode.get() != "Folded":
                            self.mode.set(mode)
        self.update_sheet_options()
        self.draw()

    def draw(self, _=None):
        self.canvas.delete("all")
        signature = self.current_signature()
        approval = self.archived or self.job.approval_for(signature)
        view = "Archived proof" if self.archived else "Signature"
        self.caption.set(f"{view} {signature.number}   ·   {signature.stock.name}")
        state = f"Signed by {approval.signer}   ·   {approval.digest[:12]}" if approval else "Proof required"
        reading_state = self.reading_summary(signature, approval)
        self.status.set(f"{state}   ·   {reading_state}   ·   {signature.capacity} binding slots")
        if self.mode.get() == "Folded":
            self.draw_folded(signature)
        else:
            self.draw_sheet(signature)

    def reading_summary(self, signature, approval):
        if self.archived is not None:
            if approval.reading is None:
                return "no folded reading evidence"
            item = approval.reading
            return f"folded reading by {item.reader} · complete"
        item = self.job.latest_reading(signature)
        if item is None:
            return "no folded reading yet"
        if item.complete:
            return f"folded reading by {item.reader} · complete"
        if item.break_ is not None:
            return f"folded reading break at leaf {item.break_.leaf} · {item.break_.reason}"
        return f"folded reading {len(item.observations)}/{item.capacity} leaves"

    def draw_sheet(self, signature):
        canvas, stock = self.canvas, signature.stock
        width, height = canvas.winfo_width(), canvas.winfo_height()
        scale = max(0.05, min((width - 44) / stock.width, (height - 62) / stock.height))
        x, y = (width - stock.width * scale) / 2, (height - stock.height * scale) / 2
        right, bottom = x + stock.width * scale, y + stock.height * scale
        canvas.create_rectangle(x, y, right, bottom, fill=PAPER, outline=INK)
        allowance = stock.margin * scale
        canvas.create_rectangle(x + allowance, y + allowance, right - allowance, bottom - allowance,
                                outline="#89998e", dash=(4, 3))
        fold = (x + right) / 2
        canvas.create_line(fold, y, fold, bottom, fill=INK, dash=(3, 3))
        sheet = signature.sheets[self.sheet.get() - 1]
        side = self.mode.get().lower()
        canvas.create_text(x, y - 12, anchor="w", fill=INK,
                           text=f"Sheet {sheet.number}  ·  {side}  ·  {stock.width} × {stock.height} mm")
        selected = self.pages.selection()
        for placement in getattr(sheet, side):
            slot, rect = placement.slot, placement.trim
            center = (x + fold) / 2 if placement.panel == "left" else (fold + right) / 2
            if rect is None:
                canvas.create_text(center, (y + bottom) / 2, text=f"Padding · slot {slot.binding}", fill=INK)
                continue
            x0, y0 = x + rect.x * scale, y + rect.y * scale
            x1, y1 = x0 + rect.width * scale, y0 + rect.height * scale
            active = bool(selected and slot.page.id == selected[0])
            outline = "#9e3f22" if not trim_fits(placement, stock) else BAND
            canvas.create_rectangle(x0, y0, x1, y1, fill="#f0f3eb", outline=outline, width=3 if active else 1)
            mirrored = placement.rotation == 180
            band_height = (y1 - y0) * 0.18
            band_top, band_bottom = (y1 - band_height, y1) if mirrored else (y0, y0 + band_height)
            canvas.create_rectangle(x0, band_top, x1, band_bottom, fill=BAND, width=0)
            canvas.create_text((x0 + x1) / 2, (band_top + band_bottom) / 2,
                               text=f"{slot.number} · {slot.page.title}", width=max(1, x1 - x0 - 8),
                               angle=placement.rotation, justify="center", fill="white")
            if y1 - y0 > 80:
                canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2,
                                   text="\n".join(slot.page.lines), width=max(1, x1 - x0 - 14),
                                   angle=placement.rotation, justify="center", fill=INK)

    def draw_folded(self, signature):
        canvas = self.canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        columns = 4
        rows = (signature.capacity + columns - 1) // columns
        cell_width, cell_height = max(1, (width - 32) / columns), max(1, (height - 52) / rows)
        approval = self.archived or self.job.approval_for(signature)
        reading = approval.reading if self.archived is not None else self.job.latest_reading(signature)
        header = "Folded reading order  ·  verify actual sheet/side/panel leaf by leaf"
        if reading is not None:
            if reading.complete:
                header += f"  ·  reading complete by {reading.reader}"
            elif reading.break_ is not None:
                header += f"  ·  break at leaf {reading.break_.leaf}: {reading.break_.reason}"
        else:
            header += "  ·  no reading yet"
        canvas.create_text(16, 18, anchor="w", fill=INK, text=header)
        sources = {
            placement.slot.binding: (sheet.number, side, placement.panel)
            for sheet in signature.sheets
            for side in ("front", "back")
            for placement in getattr(sheet, side)
        }
        selected = self.pages.selection()
        for i, slot in enumerate(signature.slots):
            x = 16 + i % columns * cell_width
            y = 34 + i // columns * cell_height
            right, bottom = x + cell_width - 5, y + cell_height - 5
            tag = f"binding-{slot.binding}"
            active = bool(slot.page and selected and slot.page.id == selected[0])
            outline = BAND
            if reading is not None and reading.break_ is not None and reading.break_.leaf == i + 1:
                outline = FAULT
            elif reading is not None and i < len(reading.observations):
                outline = OK
            canvas.create_rectangle(x, y, right, bottom, fill=PAPER if slot.page else WASH,
                                    outline=outline, width=3 if active else 1, tags=(tag,))
            label = f"{slot.number}\n{slot.page.title}" if slot.page else "Tail blank"
            sheet, side, panel = sources[slot.binding]
            note = ""
            if reading is not None and i < len(reading.observations):
                observed = reading.observations[i]
                note = f"\nRead as: {'blank' if observed == BLANK else observed}  ✓"
            canvas.create_text((x + right) / 2, (y + bottom) / 2, justify="center", fill=INK,
                               width=max(1, cell_width - 12),
                               text=f"{label}\nSheet {sheet} · {side} {panel}{note}", tags=(tag,))
            if slot.page is not None:
                canvas.tag_bind(tag, "<Button-1>", lambda _, page_id=slot.page.id: self.focus_page(page_id))

    def focus_page(self, page_id):
        self.pages.selection_set(page_id)
        self.pages.see(page_id)


class ReadingDialog(tk.Toplevel):
    """Leaf-by-leaf reading against the real folded position of every leaf."""

    def __init__(self, parent, workbench, signature, session):
        super().__init__(parent)
        self.title(f"Read folded proof — signature {signature.number}")
        self.transient(parent)
        self.grab_set()
        self.workbench, self.signature, self.session = workbench, signature, session
        self.leaves = folded_leaves(signature)
        self.message = tk.StringVar()
        self.entry = tk.StringVar()

        ttk.Label(
            self,
            text=(
                f"Proofreader: {session.reader}   ·   {signature.stock.name}   ·   "
                f"{signature.capacity} leaves\n"
                "Turn the hand-folded proof in order. Enter the logical page number printed on "
                "each leaf, or 0 for a tail blank."
            ),
            padding=(12, 10),
            justify="left",
        ).pack(anchor="w")

        table = ttk.Frame(self, padding=(12, 0))
        table.pack(fill="both", expand=True)
        columns = ("leaf", "position", "observed", "state")
        self.tree = ttk.Treeview(table, columns=columns, show="headings", height=signature.capacity, selectmode="browse")
        for column, label, width in (
            ("leaf", "Leaf", 60), ("position", "Actual folded position", 240),
            ("observed", "Observed", 120), ("state", "State", 220),
        ):
            self.tree.heading(column, text=label)
            self.tree.column(column, width=width, minwidth=50, stretch=column == "position")
        self.tree.tag_configure("ok", foreground=OK)
        self.tree.tag_configure("fault", foreground=FAULT)
        self.tree.tag_configure("next", background=WASH)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")

        controls = ttk.Frame(self, padding=(12, 8))
        controls.pack(fill="x")
        ttk.Label(controls, textvariable=self.message, foreground=FAULT).pack(anchor="w", pady=(0, 6))
        row = ttk.Frame(controls)
        row.pack(fill="x")
        ttk.Label(row, text="Page number on this leaf (0 = tail blank)").pack(side="left")
        widget = ttk.Entry(row, textvariable=self.entry, width=8)
        widget.pack(side="left", padx=6)
        widget.bind("<Return>", lambda _: self.submit())
        ttk.Button(row, text="Record leaf", command=self.submit).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Tail blank (0)", command=lambda: self.submit(BLANK)).pack(side="left")
        ttk.Button(row, text="Resume from break leaf", command=self.resume).pack(side="left", padx=(6, 0))
        ttk.Button(controls, text="Finish and keep reading", command=self.finish).pack(anchor="e", pady=(8, 0))
        self.bind("<Escape>", lambda _: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        widget.focus_set()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for index, leaf in enumerate(self.leaves):
            position = f"Sheet {leaf.sheet} · {leaf.side} {leaf.panel}"
            if index < len(self.session.observations):
                observed = self.session.observations[index]
                state, tag = "read", "ok"
            elif self.session.break_ is not None and leaf.leaf == self.session.break_.leaf:
                observed, state, tag = "", f"BREAK · {self.session.break_.reason}", "fault"
            elif index == len(self.session.observations) and self.session.break_ is None:
                observed, state, tag = "", "next leaf to read", "next"
            else:
                observed, state, tag = "", "waiting", ""
            self.tree.insert(
                "", "end",
                values=(leaf.leaf, position, "blank" if observed == BLANK else observed, state),
                tags=(tag,),
            )
        if self.session.complete:
            self.message.set("Every leaf matches the folded proof. Finish to keep this reading as signing evidence.")
        elif self.session.break_ is not None:
            self.message.set(
                f"First break at leaf {self.session.break_.leaf}: {self.session.break_.detail}. "
                "Correct the reading from this leaf before continuing."
            )
        else:
            self.message.set("")

    def submit(self, explicit=None):
        if explicit is None:
            raw = self.entry.get().strip()
            try:
                value = int(raw)
            except ValueError:
                self.message.set("Enter the printed logical page number, or 0 for a tail blank.")
                return
        else:
            value = explicit
        try:
            failure = self.session.record_observation(value)
        except ValueError as exc:
            self.message.set(str(exc))
            return
        self.entry.set("")
        if failure is not None:
            self.message.set(f"First break at leaf {failure.leaf}: {failure.detail}")
        self.refresh()

    def resume(self):
        if self.session.break_ is None:
            self.message.set("There is no break to resume from.")
            return
        self.session.resume()
        self.refresh()

    def finish(self):
        self.workbench.commit_reading(self.session)
        if self.session.complete:
            messagebox.showinfo(
                "Read folded proof",
                f"All {self.session.capacity} leaves verified. The reading can now support signing.",
                parent=self,
            )
        self.destroy()

    def close(self):
        if self.session.observations or self.session.break_ is not None:
            self.workbench.commit_reading(self.session)
        self.destroy()


class ReadingDetail(tk.Toplevel):
    """Open a saved reading, including superseded proofs and their break point."""

    def __init__(self, parent, item):
        super().__init__(parent)
        self.title(f"Folded reading — signature {item.signature_number}")
        self.transient(parent)
        headline = (
            f"Reader: {item.reader}   ·   Stock: {item.stock}   ·   "
            f"{'complete' if item.complete else 'incomplete'}   ·   digest {item.digest[:12]}"
        )
        ttk.Label(self, text=headline, padding=(12, 10)).pack(anchor="w")
        if item.break_ is not None:
            ttk.Label(
                self,
                text=f"First break at leaf {item.break_.leaf} ({item.break_.reason}): {item.break_.detail}",
                padding=(12, 0), foreground=FAULT,
            ).pack(anchor="w")
        columns = ("leaf", "expected", "observed", "state")
        tree = ttk.Treeview(self, columns=columns, show="headings", height=item.capacity + 1)
        for column, label, width in (
            ("leaf", "Leaf", 60), ("expected", "Expected on folded proof", 200),
            ("observed", "Observed", 120), ("state", "State", 180),
        ):
            tree.heading(column, text=label)
            tree.column(column, width=width, minwidth=50)
        tree.tag_configure("ok", foreground=OK)
        tree.tag_configure("fault", foreground=FAULT)
        tree.pack(fill="both", expand=True, padx=12, pady=10)
        for index in range(item.capacity):
            expected = item.expected[index]
            if index < len(item.observations):
                observed = item.observations[index]
                state, tag = "read", "ok"
            elif item.break_ is not None and item.break_.leaf == index + 1:
                observed, state, tag = "", f"BREAK · {item.break_.reason}", "fault"
            else:
                observed, state, tag = "", "not reached", ""
            tree.insert(
                "", "end",
                values=(
                    index + 1,
                    "tail blank" if expected == BLANK else f"page {expected}",
                    "blank" if observed == BLANK else observed,
                    state,
                ),
                tags=(tag,),
            )
        ttk.Button(self, text="Close", command=self.destroy).pack(anchor="e", padx=12, pady=(0, 12))


def main():
    parser = argparse.ArgumentParser(description="Open the FolioImpose desktop workbench")
    parser.add_argument("project", type=Path, nargs="?", default=SAMPLES / "field-notes.json")
    args = parser.parse_args()
    job = Job.read(args.project)
    root = tk.Tk()
    Workbench(root, args.project, job)
    root.mainloop()
