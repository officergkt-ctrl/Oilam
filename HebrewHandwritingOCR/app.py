import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from PIL import Image, ImageOps

APP_TITLE = "Hebrew Handwriting OCR"
MODEL_FILES = ("mishkefet-v1.pt", "hebrew_char6.pkl", "hebrew_words.pkl")


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent


class HebrewOCRApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("900x680")
        self.root.minsize(650, 500)
        self.image_path: Path | None = None
        self.recognizer = None

        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        outer = ttk.Frame(root, padding=18)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="Hebrew Handwriting OCR", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(
            outer,
            text="Convert handwritten Hebrew pages into editable text — all processing stays on this computer.",
            wraplength=820,
        ).pack(anchor="w", pady=(4, 14))

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=(0, 10))
        self.open_button = ttk.Button(actions, text="Open image…", command=self.open_image)
        self.open_button.pack(side="left")
        self.run_button = ttk.Button(actions, text="Recognize handwriting", command=self.start_recognition, state="disabled")
        self.run_button.pack(side="left", padx=8)
        self.save_button = ttk.Button(actions, text="Save text…", command=self.save_text, state="disabled")
        self.save_button.pack(side="right")
        self.copy_button = ttk.Button(actions, text="Copy text", command=self.copy_text, state="disabled")
        self.copy_button.pack(side="right", padx=8)

        self.file_label = ttk.Label(outer, text="No image selected")
        self.file_label.pack(anchor="w", pady=(0, 8))

        self.output = tk.Text(
            outer,
            wrap="word",
            font=("Arial", 16),
            padx=12,
            pady=12,
            undo=True,
            height=18,
            background="white",
            relief="solid",
            borderwidth=1,
        )
        self.output.pack(fill="both", expand=True)
        self.output.tag_configure("hebrew", justify="right")
        self.output.bind("<KeyRelease>", lambda _event: self.update_text_buttons())

        self.status = tk.StringVar(value="Ready. Choose a photo or scan of a handwritten Hebrew page.")
        ttk.Label(outer, textvariable=self.status, wraplength=820).pack(anchor="w", pady=(10, 0))

    def open_image(self):
        path = filedialog.askopenfilename(
            title="Choose a handwritten Hebrew page",
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp"), ("All files", "*.*")],
        )
        if not path:
            return
        self.image_path = Path(path)
        self.file_label.config(text=f"Selected: {self.image_path.name}")
        self.run_button.config(state="normal")
        self.status.set("Image selected. Press Recognize handwriting.")
    
    def load_recognizer(self):
        if self.recognizer is not None:
            return self.recognizer
        from hebocr.lm import CharNGramLM
        from hebocr.recognize import Recognizer
        from hebocr.wordlm import WordUnigramLM

        model_dir = app_root() / "models"
        missing = [name for name in MODEL_FILES if not (model_dir / name).is_file()]
        if missing:
            raise FileNotFoundError("Missing model files: " + ", ".join(missing))
        self.recognizer = Recognizer(
            str(model_dir / "mishkefet-v1.pt"),
            lm=CharNGramLM.load(str(model_dir / "hebrew_char6.pkl")),
            lm_weight=0.4,
            beam_width=12,
            word_lm=WordUnigramLM.load(str(model_dir / "hebrew_words.pkl")),
            word_weight=0.2,
        )
        return self.recognizer

    def start_recognition(self):
        if not self.image_path:
            return
        self.open_button.config(state="disabled")
        self.run_button.config(state="disabled")
        self.status.set("Loading the offline Hebrew handwriting model…")
        threading.Thread(target=self.recognize_worker, daemon=True).start()

    def recognize_worker(self):
        try:
            recognizer = self.load_recognizer()
            with Image.open(self.image_path) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
            transcript, _records = recognizer.read_page(image)
            self.root.after(0, self.show_result, transcript, None)
        except Exception as exc:
            self.root.after(0, self.show_result, "", str(exc))

    def show_result(self, transcript: str, error: str | None):
        self.open_button.config(state="normal")
        self.run_button.config(state="normal" if self.image_path else "disabled")
        if error:
            self.status.set("Recognition failed.")
            messagebox.showerror("Recognition error", error)
            return
        self.output.delete("1.0", "end")
        self.output.insert("1.0", transcript, "hebrew")
        self.update_text_buttons()
        self.status.set("Finished. Review the text and correct any recognition mistakes.")

    def update_text_buttons(self):
        has_text = bool(self.output.get("1.0", "end-1c").strip())
        state = "normal" if has_text else "disabled"
        self.copy_button.config(state=state)
        self.save_button.config(state=state)

    def copy_text(self):
        text = self.output.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.set("Text copied to clipboard.")

    def save_text(self):
        path = filedialog.asksaveasfilename(
            title="Save recognized Hebrew text",
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        Path(path).write_text(self.output.get("1.0", "end-1c"), encoding="utf-8-sig")
        self.status.set(f"Saved: {Path(path).name}")


def main():
    root = tk.Tk()
    HebrewOCRApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
