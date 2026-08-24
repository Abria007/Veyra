"""
Meeting Summarizer
------------------
Upload a meeting video -> extract audio -> transcribe locally with Whisper
-> summarize with the Claude API in whichever format you choose
(concise summary, detailed notes, bullet points, action items, or a
custom instruction you type in).

SETUP
-----
1. Install ffmpeg on your system (not a pip package):
     - macOS:   brew install ffmpeg
     - Ubuntu:  sudo apt install ffmpeg
     - Windows: https://ffmpeg.org/download.html (add to PATH)

2. Install Python dependencies:
     pip install openai-whisper anthropic pygame

3. Set your Claude API key as an environment variable before launching:
     export ANTHROPIC_API_KEY="sk-ant-..."      (macOS/Linux)
     setx ANTHROPIC_API_KEY "sk-ant-..."        (Windows)
   If it's not set, the app will prompt you for it at startup instead.

4. Run:
     python meeting_summarizer.py
"""

import os
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog

import pygame
import whisper
from anthropic import Anthropic

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

WHISPER_MODEL_SIZE = "base"     # tiny/base/small/medium/large - bigger = more accurate, slower
CLAUDE_MODEL = "claude-sonnet-5"

# Roughly how many words of transcript we're comfortable sending in one shot
# before switching to chunked (map-reduce style) summarization.
CHUNK_WORD_THRESHOLD = 6000
CHUNK_WORD_SIZE = 4000

FORMAT_PROMPTS = {
    "Concise Summary": (
        "Write a concise summary of this meeting transcript in 3-6 sentences. "
        "Focus on the main topic, key points discussed, and outcome."
    ),
    "Detailed Notes": (
        "Turn this meeting transcript into detailed, well-organized notes. "
        "Use headings for distinct topics/agenda items and short paragraphs "
        "or sub-bullets under each. Capture context, not just conclusions."
    ),
    "Bullet Points": (
        "Summarize this meeting transcript as a clean bulleted list of the "
        "key points discussed. One bullet per distinct point, no sub-narration."
    ),
    "Action Items & Decisions": (
        "Extract only the concrete decisions made and action items assigned "
        "from this meeting transcript. Format as two sections: 'Decisions' "
        "and 'Action Items' (with owner and due date if mentioned). If a "
        "category has nothing to report, say so briefly."
    ),
}

# ---------------------------------------------------------------------------
# Core logic (no GUI dependencies - easy to test/reuse on its own)
# ---------------------------------------------------------------------------


def extract_audio(video_path: str, output_audio_path: str) -> None:
    command = [
        "ffmpeg", "-y", "-i", video_path,
        "-vn", "-acodec", "mp3", output_audio_path,
    ]
    subprocess.run(command, check=True, capture_output=True)


def transcribe_audio(model, audio_path: str) -> str:
    result = model.transcribe(audio_path)
    return result["text"].strip()


def _chunk_text(text: str, words_per_chunk: int) -> list:
    words = text.split()
    return [
        " ".join(words[i:i + words_per_chunk])
        for i in range(0, len(words), words_per_chunk)
    ]


def summarize_text(client: Anthropic, transcript: str, format_name: str,
                    custom_instruction: str = "") -> str:
    """
    Summarize a transcript in the requested format using the Claude API.
    Long transcripts are chunked and summarized hierarchically:
    each chunk is summarized on its own, then those partial summaries
    are combined into one final pass in the requested format.
    """
    instruction = custom_instruction.strip() if format_name == "Custom" else FORMAT_PROMPTS[format_name]

    word_count = len(transcript.split())

    if word_count <= CHUNK_WORD_THRESHOLD:
        return _call_claude(
            client,
            f"{instruction}\n\nTranscript:\n{transcript}",
        )

    # Long transcript: summarize chunks first, then combine.
    chunks = _chunk_text(transcript, CHUNK_WORD_SIZE)
    partial_summaries = []
    for i, chunk in enumerate(chunks, start=1):
        partial = _call_claude(
            client,
            "This is part of a longer meeting transcript "
            f"(section {i} of {len(chunks)}). Summarize the key points, "
            "decisions, and action items from this section in a few "
            f"sentences.\n\nTranscript section:\n{chunk}",
        )
        partial_summaries.append(f"Section {i} summary:\n{partial}")

    combined = "\n\n".join(partial_summaries)
    return _call_claude(
        client,
        f"{instruction}\n\n"
        "Below are section-by-section summaries of a full meeting "
        "transcript. Combine them into a single coherent result in the "
        f"requested format, removing redundancy across sections.\n\n{combined}",
    )


def _call_claude(client: Anthropic, prompt: str) -> str:
    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(block.text for block in response.content if block.type == "text").strip()


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------


class MeetingSummarizerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Meeting Summarizer")
        self.root.geometry("820x760")
        self.root.configure(bg="#f0f5f9")

        self.video_path = None
        self.audio_path = None
        self.transcription = ""
        self.audio_playing = False
        self.whisper_model = None  # loaded lazily on first use, in a thread

        self.client = self._init_claude_client()

        header_font = ("Helvetica", 16, "bold")
        button_font = ("Verdana", 10, "bold")
        label_font = ("Calibri", 12)

        tk.Label(root, text="Meeting Summarizer", font=header_font,
                 bg="#f0f5f9", fg="#2c3e50").pack(pady=10)

        tk.Label(root, text="Upload a meeting video (MP4)", bg="#f0f5f9",
                 font=label_font).pack()
        self.select_button = tk.Button(root, text="Select Video", font=button_font,
                                        bg="#4CAF50", fg="white", activebackground="#45a049",
                                        command=self.select_file)
        self.select_button.pack(pady=8)

        self.selected_file_label = tk.Label(root, text="No file selected", wraplength=550,
                                             bg="#f0f5f9", fg="#555")
        self.selected_file_label.pack()

        self.transcribe_button = tk.Button(root, text="Transcribe", font=button_font,
                                            bg="#9C27B0", fg="white", activebackground="#8e24aa",
                                            state=tk.DISABLED, command=self.transcribe)
        self.transcribe_button.pack(pady=5)

        # --- Format selection ---
        format_frame = tk.Frame(root, bg="#f0f5f9")
        format_frame.pack(pady=6)

        tk.Label(format_frame, text="Summary format:", bg="#f0f5f9",
                 font=label_font).grid(row=0, column=0, padx=(0, 8))

        self.format_var = tk.StringVar(value="Concise Summary")
        format_options = list(FORMAT_PROMPTS.keys()) + ["Custom"]
        self.format_menu = tk.OptionMenu(format_frame, self.format_var, *format_options,
                                          command=self._on_format_change)
        self.format_menu.config(font=label_font)
        self.format_menu.grid(row=0, column=1)

        self.custom_entry = tk.Entry(root, width=80, font=label_font, state=tk.DISABLED)
        self.custom_entry.pack(pady=4)
        self.custom_entry.insert(0, "")

        self.summarize_button = tk.Button(root, text="Summarize", font=button_font,
                                           bg="#2196F3", fg="white", activebackground="#1e88e5",
                                           state=tk.DISABLED, command=self.summarize)
        self.summarize_button.pack(pady=5)

        self.status_label = tk.Label(root, text="", bg="#f0f5f9", fg="gray")
        self.status_label.pack()

        tk.Label(root, text="Output:", bg="#f0f5f9", font=label_font,
                 fg="#2c3e50").pack(pady=5)
        self.output_text = scrolledtext.ScrolledText(root, wrap=tk.WORD, height=18, width=95,
                                                       bg="#ffffff", fg="#333333",
                                                       font=("Courier New", 10),
                                                       insertbackground="#000000")
        self.output_text.pack(padx=10, pady=5)

        self.audio_controls_frame = tk.Frame(root, bg="#f0f5f9")
        self.audio_controls_frame.pack(pady=10)

        self.play_pause_button = tk.Button(self.audio_controls_frame, text="Play Audio",
                                            font=button_font, bg="#FF9800", fg="white",
                                            activebackground="#fb8c00", state=tk.DISABLED,
                                            command=self.toggle_audio)
        self.play_pause_button.pack()

        pygame.mixer.init()

    # -- setup helpers --------------------------------------------------

    def _init_claude_client(self):
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            api_key = simpledialog.askstring(
                "Claude API Key",
                "ANTHROPIC_API_KEY not found in environment.\n"
                "Paste your Claude API key to continue:",
                show="*",
            )
        if not api_key:
            messagebox.showerror(
                "API Key Required",
                "A Claude API key is required for summarization. "
                "You can still transcribe without it, but Summarize will fail."
            )
            return None
        return Anthropic(api_key=api_key)

    def _on_format_change(self, selected):
        if selected == "Custom":
            self.custom_entry.config(state=tk.NORMAL)
            if not self.custom_entry.get():
                self.custom_entry.insert(0, "e.g. Summarize this as a 5-slide outline")
        else:
            self.custom_entry.delete(0, tk.END)
            self.custom_entry.config(state=tk.DISABLED)

    # -- file selection ---------------------------------------------------

    def select_file(self):
        file_path = filedialog.askopenfilename(filetypes=[("MP4 files", "*.mp4")])
        if file_path:
            self.video_path = file_path
            self.transcription = ""
            self.selected_file_label.config(text=f"Selected: {os.path.basename(file_path)}")
            self.transcribe_button.config(state=tk.NORMAL)
            self.summarize_button.config(state=tk.DISABLED)
            self.play_pause_button.config(state=tk.DISABLED)

    # -- transcription (threaded) -----------------------------------------

    def transcribe(self):
        self.transcribe_button.config(state=tk.DISABLED)
        self.select_button.config(state=tk.DISABLED)
        self.status_label.config(text="Extracting and transcribing... this can take a while")
        self.output_text.delete(1.0, tk.END)
        threading.Thread(target=self._transcribe_worker, daemon=True).start()

    def _transcribe_worker(self):
        try:
            if self.whisper_model is None:
                self.root.after(0, lambda: self.status_label.config(text="Loading Whisper model..."))
                self.whisper_model = whisper.load_model(WHISPER_MODEL_SIZE)

            self.audio_path = "temp_output.mp3"
            self.root.after(0, lambda: self.status_label.config(text="Extracting audio..."))
            extract_audio(self.video_path, self.audio_path)

            self.root.after(0, lambda: self.status_label.config(text="Transcribing (Whisper)..."))
            transcription = transcribe_audio(self.whisper_model, self.audio_path)
            self.transcription = transcription

            def on_success():
                self.output_text.insert(tk.END, f"[Transcription]:\n{self.transcription}\n\n")
                self.status_label.config(text="Transcription complete.")
                self.play_pause_button.config(state=tk.NORMAL)
                try:
                    pygame.mixer.music.load(self.audio_path)
                except Exception:
                    pass
                self.summarize_button.config(state=tk.NORMAL if self.client else tk.DISABLED)
                self.transcribe_button.config(state=tk.NORMAL)
                self.select_button.config(state=tk.NORMAL)

            self.root.after(0, on_success)

        except Exception as e:
            err = str(e)

            def on_error():
                messagebox.showerror("Error", err)
                self.status_label.config(text="Failed to transcribe.")
                self.transcribe_button.config(state=tk.NORMAL)
                self.select_button.config(state=tk.NORMAL)

            self.root.after(0, on_error)

    # -- summarization (threaded) -----------------------------------------

    def summarize(self):
        if not self.transcription:
            messagebox.showinfo("Info", "Please transcribe first.")
            return
        if not self.client:
            messagebox.showerror("Error", "No Claude API key configured.")
            return

        format_name = self.format_var.get()
        custom_instruction = self.custom_entry.get() if format_name == "Custom" else ""
        if format_name == "Custom" and not custom_instruction.strip():
            messagebox.showinfo("Info", "Type your custom formatting instruction first.")
            return

        self.summarize_button.config(state=tk.DISABLED)
        self.status_label.config(text="Summarizing with Claude...")
        threading.Thread(
            target=self._summarize_worker,
            args=(format_name, custom_instruction),
            daemon=True,
        ).start()

    def _summarize_worker(self, format_name, custom_instruction):
        try:
            summary = summarize_text(self.client, self.transcription, format_name, custom_instruction)

            def on_success():
                self.output_text.insert(tk.END, f"[Summary - {format_name}]:\n{summary}\n")
                self.status_label.config(text="Summary ready.")
                self.summarize_button.config(state=tk.NORMAL)

            self.root.after(0, on_success)

        except Exception as e:
            err = str(e)

            def on_error():
                messagebox.showerror("Error", err)
                self.status_label.config(text="Failed to summarize.")
                self.summarize_button.config(state=tk.NORMAL)

            self.root.after(0, on_error)

    # -- audio playback -----------------------------------------------------

    def toggle_audio(self):
        if self.audio_playing:
            pygame.mixer.music.pause()
            self.play_pause_button.config(text="Play Audio")
            self.audio_playing = False
        else:
            if pygame.mixer.music.get_pos() > 0:
                pygame.mixer.music.unpause()
            else:
                pygame.mixer.music.play()
            self.play_pause_button.config(text="Pause Audio")
            self.audio_playing = True


if __name__ == "__main__":
    root = tk.Tk()
    app = MeetingSummarizerApp(root)
    root.mainloop()
