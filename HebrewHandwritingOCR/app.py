import json
import os
import re
import sqlite3
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from pathlib import Path

from PIL import Image, ImageOps

APP_TITLE = "Torah Handwriting OCR"
TORAH_STARTER_WORDS = ["תיקו", "איבעיא", "פשיטא", "מנא", "לן", "הכא", "התם", "איתמר", "מתניתין", "ברייתא", "גמרא", "תוספות", "רשב״א", "ריטב״א", "רמב״ם", "רמב״ן", "רא״ש", "שו״ע", "סמ״ע", "ש״ך", "קצות", "נתיבות", "חידושי", "הלכה", "אגדה", "אמורא", "תנא", "מימרא", "סוגיא", "קושיא", "תירוץ"]
MODEL_FILES = ("mishkefet-v1.pt", "hebrew_char6.pkl", "hebrew_words.pkl")
LOW_CONFIDENCE = 0.78


def app_root():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def data_root():
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "TorahHandwritingOCR"
    base.mkdir(parents=True, exist_ok=True)
    return base


class ProfileStore:
    """Local-only profile, correction, dictionary and labelled-sample storage."""
    def __init__(self):
        self.db_path = data_root() / "profiles.sqlite3"
        self.samples_dir = data_root() / "letter_samples"
        self.samples_dir.mkdir(exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS profiles(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
                CREATE TABLE IF NOT EXISTS words(profile_id INTEGER NOT NULL, word TEXT NOT NULL,
                    PRIMARY KEY(profile_id, word));
                CREATE TABLE IF NOT EXISTS corrections(id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL,
                    original TEXT NOT NULL, corrected TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL,
                    label TEXT NOT NULL, image_path TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO profiles(name) VALUES(?)", ("Default",))
            pid = db.execute("SELECT id FROM profiles WHERE name=?", ("Default",)).fetchone()[0]
            db.executemany("INSERT OR IGNORE INTO words(profile_id,word) VALUES(?,?)", [(pid, w) for w in TORAH_STARTER_WORDS])

    def connect(self):
        return sqlite3.connect(self.db_path)

    def profiles(self):
        with self.connect() as db:
            return db.execute("SELECT name FROM profiles ORDER BY id").fetchall()

    def profile_id(self, name):
        with self.connect() as db:
            row = db.execute("SELECT id FROM profiles WHERE name=?", (name,)).fetchone()
            return row[0]

    def add_profile(self, name):
        with self.connect() as db:
            db.execute("INSERT INTO profiles(name) VALUES(?)", (name.strip(),))
            pid = db.execute("SELECT id FROM profiles WHERE name=?", (name.strip(),)).fetchone()[0]
            db.executemany("INSERT OR IGNORE INTO words(profile_id,word) VALUES(?,?)", [(pid, w) for w in TORAH_STARTER_WORDS])

    def add_word(self, pid, word):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO words VALUES(?,?)", (pid, word.strip()))

    def words(self, pid):
        with self.connect() as db:
            return [r[0] for r in db.execute("SELECT word FROM words WHERE profile_id=? ORDER BY word", (pid,))]

    def corrections(self, pid):
        with self.connect() as db:
            return db.execute("SELECT original, corrected FROM corrections WHERE profile_id=?", (pid,)).fetchall()

    def save_correction(self, pid, original, corrected):
        if original.strip() == corrected.strip():
            return 0
        with self.connect() as db:
            db.execute("INSERT INTO corrections(profile_id,original,corrected) VALUES(?,?,?)",
                       (pid, original, corrected))
        return 1

    def save_sample(self, pid, label, crop):
        name = f"profile{pid}_{len(list(self.samples_dir.glob('*.png')))+1}.png"
        path = self.samples_dir / name
        crop.save(path)
        with self.connect() as db:
            db.execute("INSERT INTO samples(profile_id,label,image_path) VALUES(?,?,?)",
                       (pid, label.strip(), str(path)))
        return path

    def counts(self, pid):
        with self.connect() as db:
            a = db.execute("SELECT COUNT(*) FROM corrections WHERE profile_id=?", (pid,)).fetchone()[0]
            b = db.execute("SELECT COUNT(*) FROM samples WHERE profile_id=?", (pid,)).fetchone()[0]
            c = db.execute("SELECT COUNT(*) FROM words WHERE profile_id=?", (pid,)).fetchone()[0]
        return a, b, c


class TorahOCRApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1180x820")
        self.root.minsize(860, 640)
        self.root.configure(bg="#0b1220")
        self.store = ProfileStore()
        self.image_path = None
        self.page_image = None
        self.recognizer = None
        self.last_raw = ""
        self.line_records = []

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#0b1220")
        style.configure("Panel.TFrame", background="#111c30")
        style.configure("TLabel", background="#0b1220", foreground="#dbe6f5", font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background="#0b1220", foreground="#91a4bd", font=("Segoe UI", 9))
        style.configure("Panel.TLabel", background="#111c30", foreground="#e7eef9", font=("Segoe UI", 10))
        style.configure("Heading.TLabel", background="#0b1220", foreground="#f4f7fc", font=("Segoe UI", 23, "bold"))
        style.configure("Subheading.TLabel", background="#111c30", foreground="#f4f7fc", font=("Segoe UI", 12, "bold"))
        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=(12, 9),
                        background="#243752", foreground="#edf5ff", borderwidth=0)
        style.map("TButton", background=[("active", "#314a6d"), ("disabled", "#1a2638")],
                  foreground=[("disabled", "#718096")])
        style.configure("Accent.TButton", background="#1686e8", foreground="white")
        style.map("Accent.TButton", background=[("active", "#329cf6"), ("disabled", "#29415b")])
        style.configure("TCombobox", padding=8, fieldbackground="#1b2a40", background="#1b2a40",
                        foreground="#edf5ff", arrowcolor="#9fc8f5")
        style.map("TCombobox", fieldbackground=[("readonly", "#1b2a40")],
                  foreground=[("readonly", "#edf5ff")])

        outer = tk.Frame(root, bg="#0b1220")
        outer.pack(fill="both", expand=True, padx=24, pady=20)

        header = tk.Frame(outer, bg="#0b1220")
        header.pack(fill="x", pady=(0, 18))
        title_area = tk.Frame(header, bg="#0b1220")
        title_area.pack(side="left", fill="x", expand=True)
        ttk.Label(title_area, text="Torah Handwriting OCR", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(title_area, text="Private, offline transcription for Hebrew and Torah manuscripts",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        self.profile_info = ttk.Label(header, text="", style="Muted.TLabel")
        self.profile_info.pack(side="right", anchor="s", padx=(12, 0), pady=5)

        workspace = tk.Frame(outer, bg="#0b1220")
        workspace.pack(fill="both", expand=True)
        sidebar = tk.Frame(workspace, bg="#111c30", width=270, padx=16, pady=16)
        sidebar.pack(side="left", fill="y", padx=(0, 16))
        sidebar.pack_propagate(False)
        ttk.Label(sidebar, text="WORKSPACE", style="Muted.TLabel").pack(anchor="w", pady=(0, 12))

        ttk.Label(sidebar, text="Handwriting profile", style="Panel.TLabel").pack(anchor="w")
        self.profile_var = tk.StringVar()
        self.profile_box = ttk.Combobox(sidebar, textvariable=self.profile_var, state="readonly")
        self.profile_box.pack(fill="x", pady=(6, 8))
        self.profile_box.bind("<<ComboboxSelected>>", lambda _e: self.refresh_profile_info())
        ttk.Button(sidebar, text="＋  New writer profile", command=self.new_profile).pack(fill="x", pady=3)
        ttk.Button(sidebar, text="＋  Add Torah dictionary word", command=self.add_word).pack(fill="x", pady=3)
        ttk.Button(sidebar, text="✎  Label a handwritten letter", command=self.train_letter).pack(fill="x", pady=3)

        tk.Frame(sidebar, bg="#263852", height=1).pack(fill="x", pady=18)
        ttk.Label(sidebar, text="HOW IT WORKS", style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        ttk.Label(sidebar, text="1. Open a scan or photo\n2. Choose the writer's profile\n3. Run offline recognition\n4. Review yellow highlights\n5. Save your corrections",
                  style="Panel.TLabel", justify="left").pack(anchor="w")
        tk.Frame(sidebar, bg="#263852", height=1).pack(fill="x", pady=18)
        ttk.Label(sidebar, text="Recognition runs locally. Your pages and profiles stay on this computer.",
                  style="Muted.TLabel", wraplength=225, justify="left").pack(anchor="w")

        main = tk.Frame(workspace, bg="#0b1220")
        main.pack(side="left", fill="both", expand=True)
        actions = tk.Frame(main, bg="#0b1220")
        actions.pack(fill="x", pady=(0, 12))
        self.open_btn = ttk.Button(actions, text="Open handwritten page…", command=self.open_image)
        self.open_btn.pack(side="left")
        self.run_btn = ttk.Button(actions, text="Recognize page", style="Accent.TButton",
                                  command=self.start_recognition, state="disabled")
        self.run_btn.pack(side="left", padx=8)
        ttk.Button(actions, text="Copy text", command=self.copy_text).pack(side="right")
        ttk.Button(actions, text="Save .txt", command=self.save_text).pack(side="right", padx=8)

        self.file_label = ttk.Label(main, text="No page selected", style="Muted.TLabel")
        self.file_label.pack(anchor="w", pady=(0, 10))

        editor_card = tk.Frame(main, bg="#111c30", padx=12, pady=12)
        editor_card.pack(fill="both", expand=True)
        editor_head = tk.Frame(editor_card, bg="#111c30")
        editor_head.pack(fill="x", pady=(0, 8))
        ttk.Label(editor_head, text="TRANSCRIPTION", style="Subheading.TLabel").pack(side="left")
        ttk.Label(editor_head, text="RTL · Edit freely", style="Muted.TLabel").pack(side="right")
        text_wrap = tk.Frame(editor_card, bg="#d9e4f2", padx=1, pady=1)
        text_wrap.pack(fill="both", expand=True)
        self.output = tk.Text(text_wrap, wrap="word", font=("Arial", 17), padx=18, pady=16,
                              undo=True, background="#f8fafc", foreground="#14243a",
                              insertbackground="#167bd1", relief="flat", borderwidth=0,
                              selectbackground="#b8dcff", selectforeground="#10233b")
        self.output.pack(fill="both", expand=True)
        self.output.tag_configure("rtl", justify="right", lmargin1=10, lmargin2=10, rmargin=10, spacing3=7)
        self.output.tag_configure("uncertain", background="#ffe7ad", foreground="#744400")
        self.output.bind("<KeyRelease>", lambda _e: self.update_controls())

        footer = tk.Frame(outer, bg="#0b1220")
        footer.pack(fill="x", pady=(12, 0))
        self.learn_btn = ttk.Button(footer, text="Save corrections to this profile",
                                    command=self.save_corrections, state="disabled")
        self.learn_btn.pack(side="left")
        self.status = tk.StringVar(value="Choose a scan or photo of a handwritten page.")
        ttk.Label(footer, textvariable=self.status, style="Muted.TLabel",
                  wraplength=600).pack(side="left", padx=14, fill="x", expand=True)
        ttk.Label(outer, text="Yellow highlighting marks lower-confidence lines; always verify the original manuscript.",
                  style="Muted.TLabel").pack(anchor="w", pady=(8, 0))
        self.refresh_profiles()

    def active_pid(self):
        return self.store.profile_id(self.profile_var.get())

    def refresh_profiles(self):
        names = [r[0] for r in self.store.profiles()]
        self.profile_box["values"] = names
        if self.profile_var.get() not in names:
            self.profile_var.set(names[0] if names else "")
        self.refresh_profile_info()

    def refresh_profile_info(self):
        if not self.profile_var.get():
            return
        c, s, w = self.store.counts(self.active_pid())
        self.profile_info.config(text=f"{c} corrections · {s} letter samples · {w} words")

    def new_profile(self):
        name = simpledialog.askstring("New handwriting profile", "Name this writer/profile:", parent=self.root)
        if not name or not name.strip():
            return
        try:
            self.store.add_profile(name.strip())
        except sqlite3.IntegrityError:
            messagebox.showwarning("Profile exists", "A profile with that name already exists.")
            return
        self.profile_var.set(name.strip())
        self.refresh_profiles()

    def add_word(self):
        word = simpledialog.askstring("Torah dictionary", "Enter a Hebrew/Aramaic word, name, or ר״ת:", parent=self.root)
        if word and word.strip():
            self.store.add_word(self.active_pid(), word.strip())
            self.refresh_profile_info()
            self.status.set("Added to this profile's personal Torah vocabulary. Future readings will prefer this spelling without blocking unknown words.")
    
    def open_image(self):
        path = filedialog.askopenfilename(title="Choose handwritten page",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp"), ("All files", "*.*")])
        if not path:
            return
        self.image_path = Path(path)
        with Image.open(path) as im:
            self.page_image = ImageOps.exif_transpose(im).convert("RGB")
        self.file_label.config(text=f"Selected: {self.image_path.name} ({self.page_image.width} × {self.page_image.height})")
        self.run_btn.config(state="normal")
        self.status.set("Page ready. Select the correct handwriting profile and recognize.")

    def load_recognizer(self):
        if self.recognizer is not None:
            return self.recognizer
        from hebocr.lm import CharNGramLM
        from hebocr.recognize import Recognizer
        from hebocr.wordlm import WordUnigramLM
        model_dir = app_root() / "models"
        missing = [n for n in MODEL_FILES if not (model_dir / n).is_file()]
        if missing:
            raise FileNotFoundError("Bundled model files missing: " + ", ".join(missing))
        self.recognizer = Recognizer(str(model_dir / MODEL_FILES[0]),
            lm=CharNGramLM.load(str(model_dir / MODEL_FILES[1])), lm_weight=0.4,
            beam_width=12, word_lm=WordUnigramLM.load(str(model_dir / MODEL_FILES[2])), word_weight=0.2)
        return self.recognizer

    def start_recognition(self):
        if self.page_image is None:
            return
        self.run_btn.config(state="disabled")
        self.open_btn.config(state="disabled")
        self.status.set("Running offline recognition…")
        threading.Thread(target=self.worker, daemon=True).start()

    def worker(self):
        try:
            rec = self.load_recognizer()
            # Restore the packaged word model before applying the selected profile's vocabulary.
            if not hasattr(rec, "_packaged_word_counts"):
                rec._packaged_word_counts = dict(rec.word_lm.counts)
                rec._packaged_word_total = rec.word_lm.total
            rec.word_lm.counts.clear()
            rec.word_lm.counts.update(rec._packaged_word_counts)
            rec.word_lm.total = rec._packaged_word_total
            # Add this writer profile's personal Torah vocabulary to the word prior.
            for term in self.store.words(self.active_pid()):
                for token in re.findall("[א-ת']+", term):
                    rec.word_lm.counts[token] += 12
                    rec.word_lm.total += 12
            rec.word_lm._cache.clear()
            transcript, records = rec.read_page(self.page_image)
            self.root.after(0, self.show_result, transcript, records, None)
        except Exception as exc:
            self.root.after(0, self.show_result, "", [], str(exc))

    def apply_profile_corrections(self, transcript):
        # Learn recurring exact word substitutions from this profile's own edits.
        mapping = {}
        for before, after in self.store.corrections(self.active_pid()):
            old, new = before.split(), after.split()
            if len(old) == len(new):
                for a, b in zip(old, new):
                    if a != b and len(a) > 1:
                        mapping[a] = b
        if mapping:
            transcript = re.sub(r"[^\s]+", lambda m: mapping.get(m.group(0), m.group(0)), transcript)
        # Dictionary entries are retained as profile vocabulary and shown in the profile
        # manager; the base recognizer's beam decoder is not silently retrained by adding a word.
        return transcript

    def show_result(self, transcript, records, error):
        self.run_btn.config(state="normal" if self.image_path else "disabled")
        self.open_btn.config(state="normal")
        if error:
            messagebox.showerror("Recognition error", error)
            self.status.set("Recognition failed.")
            return
        self.last_raw = transcript
        self.line_records = records
        corrected = self.apply_profile_corrections(transcript)
        self.output.delete("1.0", "end")
        offset = 0
        for rec in records:
            line = rec.get("text", "")
            if not line.strip():
                continue
            start = f"1.0+{offset}c"
            self.output.insert("end", line + "\n", "rtl")
            end = f"1.0+{offset + len(line)}c"
            if float(rec.get("confidence", 1.0)) < LOW_CONFIDENCE:
                self.output.tag_add("uncertain", start, end)
            offset += len(line) + 1
        if corrected != transcript:
            self.output.delete("1.0", "end")
            self.output.insert("1.0", corrected, "rtl")
            offset = 0
            for rec in records:
                line = rec.get("text", "")
                if line.strip() and float(rec.get("confidence", 1.0)) < LOW_CONFIDENCE:
                    self.output.tag_add("uncertain", f"1.0+{offset}c", f"1.0+{offset + len(line)}c")
                offset += len(line) + 1
        self.learn_btn.config(state="normal")
        self.status.set("Recognition complete. Yellow lines need careful checking. Edit the text, then save corrections to this profile.")
        self.update_controls()

    def save_corrections(self):
        corrected = self.output.get("1.0", "end-1c").strip()
        count = self.store.save_correction(self.active_pid(), self.last_raw, corrected)
        self.refresh_profile_info()
        self.status.set("Saved this correction in the selected profile. Repeated word corrections are applied to later readings.")

    def train_letter(self):
        if self.page_image is None:
            messagebox.showinfo("Choose a page first", "Open the page containing the handwritten letter.")
            return
        label = simpledialog.askstring("Label a handwritten sample", "What letter or character is this? (e.g. א, ב, ך, ר״ת)", parent=self.root)
        if not label or not label.strip():
            return
        x = simpledialog.askinteger("Crop sample", f"Left edge X (0–{self.page_image.width-1}):", minvalue=0, maxvalue=self.page_image.width-1, parent=self.root)
        if x is None: return
        y = simpledialog.askinteger("Crop sample", f"Top edge Y (0–{self.page_image.height-1}):", minvalue=0, maxvalue=self.page_image.height-1, parent=self.root)
        if y is None: return
        w = simpledialog.askinteger("Crop sample", "Crop width in pixels:", minvalue=1, maxvalue=self.page_image.width-x, parent=self.root)
        if w is None: return
        h = simpledialog.askinteger("Crop sample", "Crop height in pixels:", minvalue=1, maxvalue=self.page_image.height-y, parent=self.root)
        if h is None: return
        crop = self.page_image.crop((x, y, x+w, y+h))
        path = self.store.save_sample(self.active_pid(), label, crop)
        self.refresh_profile_info()
        self.status.set(f"Saved labelled sample {label} to this profile: {path.name}. Samples are stored locally as labelled examples for later profile-specific training.")

    def update_controls(self):
        has = bool(self.output.get("1.0", "end-1c").strip())
        self.learn_btn.config(state="normal" if has and self.last_raw else "disabled")

    def copy_text(self):
        text = self.output.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.set("Text copied.")

    def save_text(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text files", "*.txt")])
        if path:
            Path(path).write_text(self.output.get("1.0", "end-1c"), encoding="utf-8-sig")
            self.status.set(f"Saved {Path(path).name}.")

def main():
    root = tk.Tk()
    TorahOCRApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
