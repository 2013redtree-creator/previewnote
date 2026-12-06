"""Window: 노트 만들기 / 노트로 가편집 / 설정."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import media, pipeline, settings as settings_mod

APP_TITLE = "프리뷰 노트 가편집기"
LANG_LABELS = [("ko", "한국어"), ("en", "영어"), ("zh", "중국어"), ("ja", "일본어")]


def open_path(path: str) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        pass


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = settings_mod.load()
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        root.title(APP_TITLE)
        root.geometry("760x620")
        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self._note_tab(nb)
        self._cut_tab(nb)
        self._settings_tab(nb)
        self.root.after(100, self._poll)

    # ------------------------------------------------------------ tab 1
    def _note_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text="1. 노트 만들기")
        ttk.Label(f, text="원본 영상 파일 (촬영 순서대로 노트에 실립니다)").pack(anchor="w")
        box = ttk.Frame(f)
        box.pack(fill="both", expand=True, pady=4)
        self.files = tk.Listbox(box, height=8, selectmode="extended")
        self.files.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(box, command=self.files.yview)
        sb.pack(side="left", fill="y")
        self.files.config(yscrollcommand=sb.set)
        btns = ttk.Frame(f)
        btns.pack(fill="x")
        ttk.Button(btns, text="파일 추가", command=self._add_files).pack(side="left")
        ttk.Button(btns, text="폴더 추가", command=self._add_folder).pack(side="left", padx=4)
        ttk.Button(btns, text="선택 빼기", command=self._remove_files).pack(side="left")

        opt = ttk.LabelFrame(f, text="옵션", padding=6)
        opt.pack(fill="x", pady=8)
        row = ttk.Frame(opt)
        row.pack(fill="x")
        ttk.Label(row, text="인식할 언어:").pack(side="left")
        self.lang_vars = {}
        for code, label in LANG_LABELS:
            v = tk.BooleanVar(value=code in self.cfg.languages)
            self.lang_vars[code] = v
            ttk.Checkbutton(row, text=label, variable=v).pack(side="left", padx=4)
        self.spk_var = tk.BooleanVar(value=self.cfg.speakers)
        ttk.Checkbutton(opt, text="화자 구분 (목소리로 화자1, 화자2…)", variable=self.spk_var).pack(anchor="w")
        self.tr_var = tk.BooleanVar(value=self.cfg.translate)
        ttk.Checkbutton(opt, text="외국어 한글 발음·한국어 번역 (Claude API, 인터넷 필요)",
                        variable=self.tr_var).pack(anchor="w")

        out = ttk.Frame(f)
        out.pack(fill="x")
        ttk.Label(out, text="노트 저장 위치:").pack(side="left")
        self.note_out = tk.StringVar()
        ttk.Entry(out, textvariable=self.note_out).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(out, text="찾아보기", command=self._pick_note_out).pack(side="left")

        self.make_btn = ttk.Button(f, text="노트 만들기", command=self._run_note)
        self.make_btn.pack(pady=8)
        self.note_prog, self.note_label, self.note_log = self._progress_area(f)
        self.open_note_btn = ttk.Button(f, text="노트 열기", state="disabled",
                                        command=lambda: open_path(self.note_out.get()))
        self.open_note_btn.pack()

    # ------------------------------------------------------------ tab 2
    def _cut_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text="2. 노트로 가편집")
        ttk.Label(f, text="편집자가 고친 노트(.txt). 같은 폴더에 .data.json 파일이 있어야 합니다.").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=4)
        self.cut_note = tk.StringVar()
        ttk.Entry(row, textvariable=self.cut_note).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="찾아보기", command=self._pick_cut_note).pack(side="left", padx=4)
        self.cut_btn = ttk.Button(f, text="가편집 만들기", command=self._run_cut)
        self.cut_btn.pack(pady=8)
        self.cut_prog, self.cut_label, self.cut_log = self._progress_area(f)
        self.open_dir_btn = ttk.Button(f, text="결과 폴더 열기", state="disabled",
                                       command=lambda: open_path(os.path.dirname(self.cut_note.get())))
        self.open_dir_btn.pack()
        ttk.Label(f, text="Premiere: 파일 > 가져오기로 가편집_….xml 을 열고, 자막 .srt 는 타임라인으로 끌어다 놓으세요.",
                  foreground="#555").pack(anchor="w", pady=6)

    # ------------------------------------------------------------ tab 3
    def _settings_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text="설정")
        ttk.Label(f, text="Claude API 키 (발음·번역에 사용)").pack(anchor="w")
        self.key_var = tk.StringVar(value=self.cfg.api_key)
        ttk.Entry(f, textvariable=self.key_var, show="•", width=60).pack(anchor="w", pady=4)
        ttk.Label(f, text="키는 이 PC의 사용자 설정 폴더에만 저장됩니다. 비워 두면 환경변수 ANTHROPIC_API_KEY 를 씁니다.\n"
                          "키 발급: https://platform.claude.com (API Keys 메뉴)",
                  foreground="#555").pack(anchor="w")
        ttk.Label(f, text="모델").pack(anchor="w", pady=(12, 0))
        self.model_var = tk.StringVar(value=self.cfg.model)
        ttk.Entry(f, textvariable=self.model_var, width=30).pack(anchor="w", pady=4)
        ttk.Button(f, text="저장", command=self._save_settings).pack(anchor="w", pady=8)

    # ------------------------------------------------------------ helpers
    def _progress_area(self, parent):
        bar = ttk.Progressbar(parent, maximum=1000)
        bar.pack(fill="x")
        label = ttk.Label(parent, text="")
        label.pack(anchor="w")
        log = tk.Text(parent, height=8, wrap="word")
        log.pack(fill="both", expand=True, pady=4)
        return bar, label, log

    def _add_paths(self, paths) -> None:
        have = set(self.files.get(0, "end"))
        for p in paths:
            if p and p not in have:
                self.files.insert("end", p)
                have.add(p)
        if not self.note_out.get() and self.files.size():
            self.note_out.set(pipeline.default_note_path(list(self.files.get(0, "end"))))

    def _add_files(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(media.VIDEO_EXTS | media.AUDIO_EXTS))
        paths = filedialog.askopenfilenames(title="원본 영상 선택", initialdir=self.cfg.last_dir or None,
                                            filetypes=[("영상·소리", exts), ("모든 파일", "*.*")])
        if paths:
            self.cfg.last_dir = os.path.dirname(paths[0])
            self._add_paths(sorted(paths))

    def _add_folder(self) -> None:
        d = filedialog.askdirectory(title="원본 폴더 선택", initialdir=self.cfg.last_dir or None)
        if not d:
            return
        self.cfg.last_dir = d
        exts = media.VIDEO_EXTS | media.AUDIO_EXTS
        self._add_paths(sorted(os.path.join(d, n) for n in os.listdir(d)
                               if os.path.splitext(n)[1].lower() in exts))

    def _remove_files(self) -> None:
        for i in reversed(self.files.curselection()):
            self.files.delete(i)

    def _pick_note_out(self) -> None:
        p = filedialog.asksaveasfilename(title="노트 저장 위치", defaultextension=".txt",
                                         filetypes=[("텍스트", "*.txt")],
                                         initialfile=os.path.basename(self.note_out.get()) or "프리뷰노트.txt")
        if p:
            self.note_out.set(p)

    def _pick_cut_note(self) -> None:
        p = filedialog.askopenfilename(title="고친 노트 선택", filetypes=[("텍스트", "*.txt")],
                                       initialdir=self.cfg.last_dir or None)
        if p:
            self.cut_note.set(p)

    def _save_settings(self) -> None:
        self.cfg.api_key = self.key_var.get().strip()
        self.cfg.model = self.model_var.get().strip() or "claude-opus-5-5"
        settings_mod.save(self.cfg)
        messagebox.showinfo(APP_TITLE, "저장했습니다.")

    def _collect_options(self) -> None:
        self.cfg.languages = [c for c, v in self.lang_vars.items() if v.get()] or ["ko"]
        self.cfg.speakers = self.spk_var.get()
        self.cfg.translate = self.tr_var.get()
        self.cfg.api_key = self.key_var.get().strip()
        self.cfg.model = self.model_var.get().strip() or "claude-opus-5-5"
        settings_mod.save(self.cfg)

    # ------------------------------------------------------------ jobs
    def _start(self, fn, kind: str) -> None:
        if self.busy:
            return
        self.busy = True
        self.make_btn.config(state="disabled")
        self.cut_btn.config(state="disabled")

        def run():
            try:
                res = fn(lambda label, f: self.q.put(("progress", kind, label, f)))
                self.q.put(("done", kind, res))
            except pipeline.UserError as exc:
                self.q.put(("error", kind, str(exc)))
            except Exception as exc:  # noqa: BLE001
                self.q.put(("error", kind, f"예상하지 못한 오류: {exc!r}"))
        threading.Thread(target=run, daemon=True).start()

    def _run_note(self) -> None:
        paths = list(self.files.get(0, "end"))
        if not paths:
            messagebox.showwarning(APP_TITLE, "영상 파일을 하나 이상 넣으세요.")
            return
        if not self.note_out.get():
            self.note_out.set(pipeline.default_note_path(paths))
        self._collect_options()
        self.note_log.delete("1.0", "end")
        out = self.note_out.get()
        cfg = self.cfg
        self._start(lambda prog: pipeline.make_note(paths, out, cfg, prog), "note")

    def _run_cut(self) -> None:
        p = self.cut_note.get()
        if not p or not os.path.isfile(p):
            messagebox.showwarning(APP_TITLE, "고친 노트 파일을 고르세요.")
            return
        self.cut_log.delete("1.0", "end")
        self._start(lambda prog: pipeline.make_roughcut(p, progress=prog), "cut")

    def _poll(self) -> None:
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[1]
                bar, label, log = ((self.note_prog, self.note_label, self.note_log) if kind == "note"
                                   else (self.cut_prog, self.cut_label, self.cut_log))
                if msg[0] == "progress":
                    bar["value"] = int(msg[3] * 1000)
                    label.config(text=msg[2])
                    continue
                self.busy = False
                self.make_btn.config(state="normal")
                self.cut_btn.config(state="normal")
                if msg[0] == "error":
                    label.config(text="실패")
                    log.insert("end", msg[2] + "\n")
                    messagebox.showerror(APP_TITLE, msg[2])
                    continue
                res = msg[2]
                bar["value"] = 1000
                label.config(text="완료")
                if kind == "note":
                    log.insert("end", f"노트: {res.note_path}\n시간 정보: {res.data_path}\n")
                    self.open_note_btn.config(state="normal")
                    self.cut_note.set(res.note_path)
                else:
                    log.insert("end", f"{res.summary}\n가편집: {res.xml_path}\n")
                    for s in res.srt_paths:
                        log.insert("end", f"자막: {s}\n")
                    log.insert("end", f"보고서: {res.report_path}\n")
                    self.open_dir_btn.config(state="normal")
                for w in res.warnings:
                    log.insert("end", f"주의: {w}\n")
        except queue.Empty:
            pass
        self.root.after(100, self._poll)


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()
