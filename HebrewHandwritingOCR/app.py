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
        self.root.geometry("1080x760")
        self.root.minsize(760, 560)
        self.store = ProfileStore()
        self.image_path = None
        self.page_image = None
        self.recognizer = None
        self.last_raw = ""
        self.line_records = []

        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        outer = ttk.Frame(root, padding=14)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Torah Handwriting OCR", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(outer, text="Offline Hebrew and Torah-text transcription. Review highlighted uncertain lines before copying or saving.",
                  wraplength=1000).pack(anchor="w", pady=(3, 10))

        profile_bar = ttk.Frame(outer)
        profile_bar.pack(fill="x", pady=(0, 10))
        ttk.Label(profile_bar, text="Handwriting profile:").pack(side="left")
        self.profile_var = tk.StringVar()
        self.profile_box = ttk.Combobox(profile_bar, textvariable=self.profile_var, state="readonly", width=24)
        self.profile_box.pack(side="left", padx=6)
        self.profile_box.bind("<<ComboboxSelected>>", lambda _e: self.refresh_profile_info())
        ttk.Button(profile_bar, text="New profile", command=self.new_profile).pack(side="left", padx=4)
        ttk.Button(profile_bar, text="Add dictionary word", command=self.add_word).pack(side="left", padx=4)
        ttk.Button(profile_bar, text="Train a letter from image", command=self.train_letter).pack(side="left", padx=4)
        self.profile_info = ttk.Label(profile_bar, text="")
        self.profile_info.pack(side="right")
        self.refresh_profiles()

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x", pady=(0, 8))
        self.open_btn = ttk.Button(toolbar, text="Open page…", command=self.open_image)
        self.open_btn.pack(side="left")
        self.run_btn = ttk.Button(toolbar, text="Recognize", command=self.start_recognition, state="disabled")
        self.run_btn.pack(side="left", padx=6)
        self.learn_btn = ttk.Button(toolbar, text="Save corrections to profile", command=self.save_corrections, state="disabled")
        self.learn_btn.pack(side="left", padx=6)
        ttk.Button(toolbar, text="Copy", command=self.copy_text).pack(side="right")
        ttk.Button(toolbar, text="Save text…", command=self.save_text).pack(side="right", padx=6)

        self.file_label = ttk.Label(outer, text="No page selected")
        self.file_label.pack(anchor="w", pady=(0, 6))
        self.output = tk.Text(outer, wrap="word", font=("Arial", 16), padx=12, pady=12,
                              undo=True, background="white", relief="solid", borderwidth=1)
        self.output.pack(fill="both", expand=True)
        self.output.tag_configure("rtl", justify="right")
        self.output.tag_configure("uncertain", background="#ffe3a3", foreground="#6b3d00")
        self.output.bind("<KeyRelease>", lambda _e: self.update_controls())
        self.status = tk.StringVar(value="Choose a scan or photo of a handwritten page.")
        ttk.Label(outer, textvariable=self.status, wraplength=1000).pack(anchor="w", pady=(8, 0))
        ttk.Label(outer, text="Yellow lines are low-confidence readings. Confidence is a model signal, not a guarantee.",
                  foreground="#775500").pack(anchor="w", pady=(3, 0))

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
