"""strWeb - A text-only web browser styled like Notepad

JavaScript is inherently disabled — pages are fetched via urllib as raw HTML
and rendered as plain text. No JS engine runs at any point.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import warnings
from bisect import bisect_left, bisect_right
from html.parser import HTMLParser

import requests
import urllib3
warnings.filterwarnings("ignore", category=urllib3.exceptions.InsecureRequestWarning)

from PyQt5.QtCore import QPoint, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont, QPalette, QTextCharFormat, QTextCursor
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# ── Constants ─────────────────────────────────────────────────────────────────

SETTINGS_PATH = os.path.join(os.path.expanduser("~"), ".strweb.json")

TITLE_MODE_PAGE    = "page"
TITLE_MODE_STRWEB  = "strweb"
TITLE_MODE_NOTEPAD = "notepad"

HINT_KEYS      = "qwerasdf"
HINT_SLOT_LEN  = 4
INPUT_DISP_LEN = 20

_OS = 0; _OE = 1; _HS = 2; _HE = 3; _AC = 4; _IS = 5; _IE = 6

# ── Shared requests session (cookies + SSL bypass + keep-alive) ───────────────

_SESSION = requests.Session()
_SESSION.verify = False   # ignore SSL cert errors (self-signed / expired)

# ── Settings ──────────────────────────────────────────────────────────────────

class Settings:
    def __init__(self):
        self.font_size:   int  = 10
        self.last_url:    str  = ""
        self.favorites:   list = []
        self.title_mode:  str  = TITLE_MODE_PAGE
        self.win_width:   int  = 900
        self.win_height:  int  = 650
        self.tabs:        list = []
        self.current_tab: int  = 0
        self._load()

    def _load(self):
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                d = json.load(f)
            self.font_size   = int(d.get("font_size",   self.font_size))
            self.last_url    = d.get("last_url",    self.last_url)
            self.favorites   = d.get("favorites",   self.favorites)
            self.title_mode  = d.get("title_mode",  self.title_mode)
            self.win_width   = int(d.get("win_width",   self.win_width))
            self.win_height  = int(d.get("win_height",  self.win_height))
            self.tabs        = d.get("tabs",        self.tabs)
            self.current_tab = int(d.get("current_tab", self.current_tab))
        except Exception:
            pass

    def save(self):
        try:
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump({
                    "font_size":   self.font_size,
                    "last_url":    self.last_url,
                    "favorites":   self.favorites,
                    "title_mode":  self.title_mode,
                    "win_width":   self.win_width,
                    "win_height":  self.win_height,
                    "tabs":        self.tabs,
                    "current_tab": self.current_tab,
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


# ── HTML → segments ───────────────────────────────────────────────────────────

class HTMLToSegments(HTMLParser):
    _SKIP  = {"script", "style", "noscript", "iframe", "select", "textarea"}
    _BLOCK = {
        "p","div","h1","h2","h3","h4","h5","h6",
        "article","section","header","footer","main",
        "blockquote","pre","table","caption","ul","ol","dl",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._segs:  list = []
        self._buf:   list = []
        self._href        = None
        self._skip:  int  = 0
        self.forms:  dict = {}
        self._cur_form_id        = None
        self._form_counter       = 0
        self._input_counter      = 0
        self._in_button          = False
        self._btn_info: dict | None = None

    def _flush(self):
        raw = "".join(self._buf); self._buf.clear()
        parts = [re.sub(r"[ \t\r]+", " ", p) for p in raw.split("\n")]
        text = "\n".join(parts)
        if text: self._segs.append((text, self._href))

    def _ensure_newline(self):
        if self._buf:
            if not self._buf[-1].endswith("\n"): self._buf.append("\n")
        elif self._segs:
            if not self._segs[-1][0].endswith("\n"): self._segs.append(("\n", None))

    def handle_starttag(self, tag, attrs):
        t = tag.lower(); d = dict(attrs)
        if t in self._SKIP:  self._skip += 1; return
        if self._skip:       return

        if t == "form":
            fid = f"form_{self._form_counter}"; self._form_counter += 1
            self.forms[fid] = {"action": d.get("action",""),
                                "method": d.get("method","get").lower(), "hidden": {}}
            self._cur_form_id = fid; return

        if t == "input":
            itype = d.get("type","text").lower()
            name = d.get("name",""); value = d.get("value",""); ph = d.get("placeholder","")
            self._flush()
            if itype == "hidden":
                if self._cur_form_id and name:
                    self.forms[self._cur_form_id]["hidden"][name] = value
            elif itype in ("submit","button"):
                label = value or "Submit"
                self._segs.append((f"[{label}]", {
                    "type":"submit","name":name,"value":label,"form_id":self._cur_form_id}))
            elif itype not in ("checkbox","radio","file","image","reset","range","color"):
                uid = self._input_counter; self._input_counter += 1
                disp = (value or ph or "")[:INPUT_DISP_LEN].ljust(INPUT_DISP_LEN)
                self._segs.append((f"[{disp}]", {
                    "type":"input","uid":uid,"name":name,"itype":itype,
                    "value":value,"placeholder":ph,"form_id":self._cur_form_id}))
            return

        if t == "button":
            self._flush(); self._in_button = True
            self._btn_info = {"btype":d.get("type","submit").lower(),
                               "name":d.get("name",""),"value":d.get("value",""),
                               "form_id":self._cur_form_id,"_text":""}; return

        if t in self._BLOCK:   self._flush(); self._ensure_newline()
        elif t == "br":        self._flush(); self._segs.append(("\n", None))
        elif t == "li":        self._flush(); self._ensure_newline(); self._buf.append("  \u2022 ")
        elif t in ("th","td"): self._flush(); self._buf.append("  ")
        elif t == "tr":        self._flush(); self._ensure_newline()
        elif t == "a":
            self._flush(); href = d.get("href",""); self._href = href if href else None

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self._SKIP:  self._skip -= 1; return
        if self._skip:       return
        if t == "form":      self._cur_form_id = None; return
        if t == "button":
            if self._in_button and self._btn_info:
                txt   = self._btn_info["_text"].strip() or self._btn_info["value"] or "Button"
                btype = self._btn_info["btype"]
                atype = "submit" if btype != "button" else "button"
                self._segs.append((f"[{txt}]", {
                    "type":atype,"name":self._btn_info["name"],
                    "value":txt,"form_id":self._btn_info["form_id"]}))
            self._in_button = False; self._btn_info = None; return
        if t == "a":
            self._flush(); self._href = None
        elif t in self._BLOCK or t in ("li","dt","dd","tr"):
            self._flush(); self._ensure_newline()

    def handle_data(self, data):
        if self._skip: return
        if self._in_button and self._btn_info is not None:
            self._btn_info["_text"] += data
        else:
            self._buf.append(data)

    def result(self, base_url: str) -> list:
        self._flush()
        for form in self.forms.values():
            raw = form.get("action","")
            form["action"] = urllib.parse.urljoin(base_url, raw) if raw else base_url

        resolved = []
        for text, action in self._segs:
            if isinstance(action, str):
                r = urllib.parse.urljoin(base_url, action)
                action = r if r.startswith(("http://","https://")) else None
            resolved.append((text, action))

        pass1 = []
        for text, action in resolved:
            if action is None: text = re.sub(r"\n{3,}", "\n\n", text)
            pass1.append((text, action))

        out = []; trailing_nl = 0
        for text, action in pass1:
            if not text: continue
            if action is not None:
                out.append((text, action)); trailing_nl = 0
            else:
                stripped = text.lstrip("\n"); leading = len(text) - len(stripped)
                new_text = "\n" * min(leading, max(0, 2 - trailing_nl)) + stripped
                if new_text:
                    out.append((new_text, None))
                    trailing_nl = len(new_text) - len(new_text.rstrip("\n"))
        return out


# ── Network thread ────────────────────────────────────────────────────────────

# Common browser-like headers sent with every request
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",  # requests decompresses automatically
    "Connection":      "keep-alive",
    "DNT":             "1",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest":  "document",
    "Sec-Fetch-Mode":  "navigate",
    "Sec-Fetch-Site":  "none",
    "Sec-Fetch-User":  "?1",
    "Cache-Control":   "max-age=0",
}


class Fetcher(QThread):
    done = pyqtSignal(str, list, dict, str)
    fail = pyqtSignal(str)

    def __init__(self, url: str, post_data: bytes | None = None):
        super().__init__()
        self.url       = url
        self.post_data = post_data

    def run(self):
        try:
            url = self.url
            if not url.startswith(("http://","https://")):
                url = "https://" + url

            parsed = urllib.parse.urlparse(url)
            headers = {**_HEADERS, "Referer": f"{parsed.scheme}://{parsed.netloc}/"}

            if self.post_data is not None:
                resp = _SESSION.post(url, data=self.post_data, headers=headers, timeout=20, verify=False)
            else:
                resp = _SESSION.get(url, headers=headers, timeout=20, verify=False)

            final_url = resp.url
            raw = resp.content   # requests decompresses gzip/br automatically

            # Detect charset: Content-Type header → meta tag → fallback utf-8
            charset = "utf-8"
            ct = resp.headers.get("Content-Type", "")
            m = re.search(r"charset=([^\s;\"']+)", ct, re.I)
            if m:
                charset = m.group(1)
            else:
                snip = raw[:4096].decode("ascii", errors="ignore")
                mm = re.search(r'charset=["\']?([\w\-]+)', snip, re.I)
                if mm: charset = mm.group(1)

            try:
                html = raw.decode(charset, errors="replace")
            except LookupError:
                html = raw.decode("utf-8", errors="replace")

            parser = HTMLToSegments(); parser.feed(html)
            segments = parser.result(final_url)
            mt = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
            title = re.sub(r"\s+", " ", mt.group(1)).strip() if mt else final_url
            self.done.emit(final_url, segments, parser.forms, title)
        except Exception as exc:
            self.fail.emit(str(exc))


# ── Text view widget ──────────────────────────────────────────────────────────

class TextView(QTextEdit):
    link_activated = pyqtSignal(str)
    link_new_tab   = pyqtSignal(str)
    post_requested = pyqtSignal(str, bytes)
    go_back        = pyqtSignal()
    go_forward     = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setTabChangesFocus(False)
        self._interactives:  list = []
        self._inter_starts:  list = []
        self._link_idx:      int  = -1
        self._key_map:       dict = {}
        self._prev_assigned: dict = {}
        self._forms:         dict = {}
        self._field_values:  dict = {}
        self.verticalScrollBar().valueChanged.connect(self._schedule_hints)
        self._hint_timer = QTimer(self)
        self._hint_timer.setSingleShot(True)
        self._hint_timer.setInterval(0)
        self._hint_timer.timeout.connect(self._update_hints)

    # ── formats ──────────────────────────────────────────────────────────────

    def _hint_invisible_fmt(self):
        fmt = QTextCharFormat()
        fmt.setForeground(self.palette().color(QPalette.Base))
        return fmt

    @staticmethod
    def _hint_visible_fmt():
        fmt = QTextCharFormat(); fmt.setForeground(QColor("#888888")); return fmt

    @staticmethod
    def _plain_fmt():
        fmt = QTextCharFormat(); fmt.setForeground(QColor("black")); return fmt

    @staticmethod
    def _link_fmt():
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#0000CC")); fmt.setFontUnderline(True)
        fmt.setFontWeight(QFont.Bold); return fmt

    @staticmethod
    def _input_fmt():
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#222222")); fmt.setBackground(QColor("#F0F0F0")); return fmt

    @staticmethod
    def _bracket_fmt():
        fmt = QTextCharFormat(); fmt.setForeground(QColor("#666666")); return fmt

    @staticmethod
    def _button_fmt():
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#333333")); fmt.setBackground(QColor("#DCDCDC"))
        fmt.setFontWeight(QFont.Bold); return fmt

    # ── public ───────────────────────────────────────────────────────────────

    def load(self, segments: list, forms: dict, font_size: int):
        self._interactives.clear(); self._inter_starts.clear()
        self._link_idx = -1; self._key_map = {}; self._prev_assigned = {}
        self._forms = forms; self._field_values = {}
        self.clear()
        hint_inv = self._hint_invisible_fmt()
        cur = self.textCursor()
        for text, action in segments:
            if action is None:
                cur.insertText(text, self._plain_fmt())
            elif isinstance(action, str):
                os_ = cur.position()
                lf = self._link_fmt(); lf.setAnchor(True); lf.setAnchorHref(action)
                cur.insertText(text, lf); oe_ = cur.position()
                cur.insertText(" " * HINT_SLOT_LEN, hint_inv)
                self._append_inter(os_, oe_, oe_, cur.position(), action, None, None)
            elif isinstance(action, dict):
                atype = action.get("type"); os_ = cur.position()
                if atype == "input":
                    cur.insertText("[", self._bracket_fmt())
                    inner_start = cur.position()
                    uid = action["uid"]
                    val = self._field_values.get(uid, action.get("value",""))
                    cur.insertText(val[:INPUT_DISP_LEN].ljust(INPUT_DISP_LEN), self._input_fmt())
                    inner_end = cur.position()
                    cur.insertText("]", self._bracket_fmt())
                else:
                    cur.insertText(text, self._button_fmt())
                    inner_start = inner_end = None
                oe_ = cur.position()
                cur.insertText(" " * HINT_SLOT_LEN, hint_inv)
                self._append_inter(os_, oe_, oe_, cur.position(), action, inner_start, inner_end)
        cur.movePosition(QTextCursor.Start); self.setTextCursor(cur)
        self._schedule_hints()

    def _append_inter(self, os_, oe_, hs, he, action, is_, ie):
        self._interactives.append((os_, oe_, hs, he, action, is_, ie))
        self._inter_starts.append(os_)

    # ── hints ─────────────────────────────────────────────────────────────────

    def _schedule_hints(self):
        self._hint_timer.start()

    def _update_hints(self):
        if not self._interactives: return
        vp = self.viewport()
        vis_s = self.cursorForPosition(QPoint(0, 0)).position()
        vis_e = self.cursorForPosition(QPoint(max(0,vp.width()-1), max(0,vp.height()-1))).position()
        lo = max(0, bisect_left(self._inter_starts, vis_s) - 1)
        hi = min(len(self._interactives), bisect_right(self._inter_starts, vis_e) + 1)
        vis_idx: list = []
        for i in range(lo, hi):
            c = QTextCursor(self.document()); c.setPosition(self._interactives[i][_OS])
            r = self.cursorRect(c)
            if 0 <= r.top() < vp.height(): vis_idx.append(i)
        new_assigned = {idx: HINT_KEYS[slot] for slot, idx in enumerate(vis_idx[:len(HINT_KEYS)])}
        changed = {i for i in set(new_assigned)|set(self._prev_assigned)
                   if new_assigned.get(i) != self._prev_assigned.get(i)}
        hint_inv = self._hint_invisible_fmt(); hint_vis = self._hint_visible_fmt()
        for idx in changed:
            e = self._interactives[idx]
            c = QTextCursor(self.document()); c.setPosition(e[_HS]); c.setPosition(e[_HE], QTextCursor.KeepAnchor)
            if idx in new_assigned:
                c.insertText(f" [{new_assigned[idx].upper()}]", hint_vis)
            else:
                c.insertText(" " * HINT_SLOT_LEN, hint_inv)
        self._key_map = {key: (idx, self._interactives[idx][_AC]) for idx, key in new_assigned.items()}
        self._prev_assigned = new_assigned

    def _update_input_display(self, idx: int, new_value: str):
        e = self._interactives[idx]; is_, ie = e[_IS], e[_IE]
        if is_ is None: return
        c = QTextCursor(self.document()); c.setPosition(is_); c.setPosition(ie, QTextCursor.KeepAnchor)
        c.insertText(new_value[:INPUT_DISP_LEN].ljust(INPUT_DISP_LEN), self._input_fmt())

    # ── interactive dispatch ──────────────────────────────────────────────────

    def _handle_interactive(self, idx: int, action):
        if isinstance(action, str):
            self.link_activated.emit(action)
        elif isinstance(action, dict):
            t = action.get("type")
            if t == "input": self._handle_input(idx, action)
            elif t in ("submit","button"): self._handle_submit(action)

    def _handle_input(self, idx: int, action: dict):
        uid = action["uid"]; cur = self._field_values.get(uid, action.get("value",""))
        label = action.get("name") or action.get("placeholder") or "値を入力"
        echo = QLineEdit.Password if action.get("itype") == "password" else QLineEdit.Normal
        value, ok = QInputDialog.getText(self.window(), "入力", f"{label}:", echo, cur)
        if ok: self._field_values[uid] = value; self._update_input_display(idx, value)

    def _handle_submit(self, action: dict):
        form_id = action.get("form_id")
        form = self._forms.get(form_id, {}) if form_id else {}
        action_url = form.get("action",""); method = form.get("method","get").lower()
        data: dict = {}; data.update(form.get("hidden",{}))
        for entry in self._interactives:
            ia = entry[_AC]
            if isinstance(ia, dict) and ia.get("type") == "input" and ia.get("form_id") == form_id:
                name = ia.get("name","")
                if name: data[name] = self._field_values.get(ia["uid"], ia.get("value",""))
        if action.get("name"): data[action["name"]] = action.get("value","")
        if not action_url: return
        if method == "post":
            self.post_requested.emit(action_url, urllib.parse.urlencode(data).encode())
        else:
            qs = urllib.parse.urlencode({k: v for k, v in data.items() if k})
            self.link_activated.emit(f"{action_url}?{qs}" if qs else action_url)

    # ── keyboard ─────────────────────────────────────────────────────────────

    def keyPressEvent(self, event):
        key = event.key(); mod = event.modifiers(); key_char = event.text().lower()

        if key_char in self._key_map and mod == Qt.NoModifier:
            idx, action = self._key_map[key_char]; self._handle_interactive(idx, action); return
        if key_char in self._key_map and mod == Qt.ShiftModifier:
            idx, action = self._key_map[key_char]
            if isinstance(action, str): self.link_new_tab.emit(action); return

        if   key == Qt.Key_Left  and mod == Qt.NoModifier: self.go_back.emit()
        elif key == Qt.Key_Right and mod == Qt.NoModifier: self.go_forward.emit()
        elif key == Qt.Key_Up:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 30)
        elif key == Qt.Key_Down:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 30)
        elif key == Qt.Key_PageUp:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - self.verticalScrollBar().pageStep())
        elif key == Qt.Key_PageDown:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + self.verticalScrollBar().pageStep())
        elif key_char == "h" and mod == Qt.NoModifier: self.go_back.emit()
        elif key_char == "j" and mod == Qt.NoModifier:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 30)
        elif key_char == "k" and mod == Qt.NoModifier:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 30)
        elif key_char == "l" and mod == Qt.NoModifier: self.go_forward.emit()
        elif key == Qt.Key_Tab and not (mod & Qt.ShiftModifier): self._step_interactive(1)
        elif key == Qt.Key_Backtab or (key == Qt.Key_Tab and mod & Qt.ShiftModifier):
            self._step_interactive(-1)
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            if 0 <= self._link_idx < len(self._interactives):
                self._handle_interactive(self._link_idx, self._interactives[self._link_idx][_AC])
        else:
            super().keyPressEvent(event)

    def _step_interactive(self, d: int):
        if not self._interactives: return
        n = len(self._interactives)
        self._link_idx = (0 if d > 0 else n-1) if self._link_idx < 0 else (self._link_idx + d) % n
        e = self._interactives[self._link_idx]
        cur = self.textCursor(); cur.setPosition(e[_OS]); cur.setPosition(e[_OE], QTextCursor.KeepAnchor)
        self.setTextCursor(cur); self.ensureCursorVisible()

    # ── mouse ─────────────────────────────────────────────────────────────────

    def mouseMoveEvent(self, event):
        cur = self.cursorForPosition(event.pos())
        self.viewport().setCursor(
            QCursor(Qt.PointingHandCursor) if cur.charFormat().isAnchor() else QCursor(Qt.ArrowCursor))
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            cur = self.cursorForPosition(event.pos()); fmt = cur.charFormat()
            if fmt.isAnchor():
                url = fmt.anchorHref()
                if url: self.link_activated.emit(url); return
        super().mousePressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event); self._schedule_hints()


# ── Tab state ─────────────────────────────────────────────────────────────────

class TabState:
    def __init__(self):
        self.url:     str             = ""
        self.title:   str             = "新規タブ"
        self.scroll:  int             = 0
        self.history: list            = []
        self.hist_idx: int            = -1
        self.fetcher: Fetcher | None  = None
        self.view:    TextView | None = None


# ── Favorites dialog ──────────────────────────────────────────────────────────

class FavoritesDialog(QDialog):
    def __init__(self, favs: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("お気に入りの管理")
        self._favs = list(favs)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("削除するお気に入りを選択して「削除」を押してください。"))
        self._list = QListWidget(); self._refresh(); layout.addWidget(self._list)
        btns = QHBoxLayout()
        del_btn   = QPushButton("削除(&D)");   del_btn.clicked.connect(self._delete)
        close_btn = QPushButton("閉じる(&C)"); close_btn.clicked.connect(self.accept)
        btns.addWidget(del_btn); btns.addWidget(close_btn); layout.addLayout(btns)

    def _refresh(self):
        self._list.clear()
        for f in self._favs: self._list.addItem(f"{f['name']}  \u2014  {f['url']}")

    def _delete(self):
        row = self._list.currentRow()
        if row >= 0: self._favs.pop(row); self._refresh()

    def favorites(self) -> list:
        return self._favs


# ── Main window ───────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = Settings()
        self._tabs:  list[TabState] = []
        self._cur:   int            = 0   # index of active tab
        self._current_page_title: str = ""
        self._build_ui()
        self._build_menus()
        self._restore_tabs()

    # ── build UI ──────────────────────────────────────────────────────────────

    def _build_ui(self):
        self.setWindowTitle("strWeb")
        self.resize(self.settings.win_width, self.settings.win_height)
        self._stack = QStackedWidget()
        self.setCentralWidget(self._stack)

    def _apply_font(self):
        for state in self._tabs:
            if state.view:
                state.view.setFont(QFont("MS Gothic", self.settings.font_size))

    def _apply_font_to(self, view: TextView):
        view.setFont(QFont("MS Gothic", self.settings.font_size))

    # ── build menus ───────────────────────────────────────────────────────────

    def _build_menus(self):
        mb = self.menuBar()

        # ── ファイル ──
        fm = mb.addMenu("ファイル(&F)")
        a = QAction("URLを開く(&O)…", self); a.setShortcut("Ctrl+L")
        a.triggered.connect(self._open_url); fm.addAction(a)
        fm.addSeparator()
        a = QAction("お気に入りに追加(&D)", self)
        a.triggered.connect(self._add_favorite); fm.addAction(a)
        fm.addSeparator()
        a = QAction("終了(&X)", self); a.triggered.connect(self.close); fm.addAction(a)

        # ── タブ ──
        tm = mb.addMenu("タブ(&T)")
        a = QAction("新規タブ(&N)", self); a.setShortcut("Ctrl+T")
        a.triggered.connect(lambda: self._new_tab(switch_to=True)); tm.addAction(a)
        a = QAction("現在のタブを閉じる(&W)", self); a.setShortcut("Ctrl+W")
        a.triggered.connect(self._close_current_tab); tm.addAction(a)
        a = QAction("他のタブをすべて閉じる(&O)", self)
        a.triggered.connect(self._close_other_tabs); tm.addAction(a)
        tm.addSeparator()
        tm.aboutToShow.connect(lambda: self._rebuild_tab_list(tm))
        self._tab_menu = tm

        # ── お気に入り ──
        self._fav_menu = mb.addMenu("お気に入り(&A)")
        self._rebuild_fav_menu()

        # ── 設定 ──
        sm = mb.addMenu("設定(&S)")
        a = QAction("文字サイズ(&F)…", self)
        a.triggered.connect(self._change_fontsize); sm.addAction(a)
        sm.addSeparator()
        title_menu = sm.addMenu("タイトルバーの表示(&T)")
        for label, mode in [
            ("ページタイトル (デフォルト)", TITLE_MODE_PAGE),
            ("strWeb",                      TITLE_MODE_STRWEB),
            ("メモ帳",                      TITLE_MODE_NOTEPAD),
        ]:
            act = QAction(label, self, checkable=True)
            act.setChecked(self.settings.title_mode == mode)
            act.triggered.connect(lambda _c, m=mode, menu=title_menu: self._set_title_mode(m, menu))
            title_menu.addAction(act)
        self._title_menu = title_menu

    # ── tab management ────────────────────────────────────────────────────────

    def _add_tab(self, url="", title="新規タブ", scroll=0) -> TabState:
        state = TabState(); state.title = title; state.scroll = scroll
        view = TextView(); state.view = view
        self._apply_font_to(view)
        view.link_activated.connect(lambda u,  s=state: self._navigate_tab(s, u))
        view.link_new_tab.connect(  lambda u:           self._open_in_new_tab(u))
        view.post_requested.connect(lambda u, d, s=state: self._navigate_tab(s, u, post_data=d))
        view.go_back.connect(   lambda s=state: self._go_back_tab(s))
        view.go_forward.connect(lambda s=state: self._go_forward_tab(s))
        self._tabs.append(state)
        self._stack.addWidget(view)
        if url:
            self._navigate_tab(state, url)
        return state

    def _new_tab(self, url="", switch_to=True) -> TabState:
        state = self._add_tab(url=url)
        if switch_to:
            self._switch_to(len(self._tabs) - 1)
        return state

    def _open_in_new_tab(self, url: str):
        state = self._new_tab(switch_to=True)
        self._navigate_tab(state, url)

    def _switch_to(self, idx: int):
        if not (0 <= idx < len(self._tabs)): return
        self._cur = idx
        self._stack.setCurrentIndex(idx)
        state = self._tabs[idx]
        self._update_title(state.title)
        state.view.setFocus()

    def _restore_tabs(self):
        tabs_data = self.settings.tabs
        cur       = self.settings.current_tab
        if not tabs_data:
            url = self.settings.last_url
            self._add_tab(url=url, title="新規タブ" if not url else "読み込み中…")
        else:
            for td in tabs_data:
                self._add_tab(url=td.get("url",""), title=td.get("title","新規タブ"),
                               scroll=td.get("scroll", 0))
        safe = min(cur, max(0, len(self._tabs) - 1))
        self._switch_to(safe)

    def _close_tab_by_index(self, idx: int):
        if not (0 <= idx < len(self._tabs)): return
        if len(self._tabs) == 1:
            # Clear without removing
            state = self._tabs[0]
            if state.fetcher and state.fetcher.isRunning():
                state.fetcher.terminate(); state.fetcher.wait()
            state.url = ""; state.title = "新規タブ"
            state.history = []; state.hist_idx = -1
            state.view.clear()
            self._update_title("新規タブ")
            return
        state = self._tabs[idx]
        if state.fetcher and state.fetcher.isRunning():
            state.fetcher.terminate(); state.fetcher.wait()
        self._stack.removeWidget(state.view)
        state.view.deleteLater()
        self._tabs.pop(idx)
        new_cur = min(self._cur, len(self._tabs) - 1)
        self._switch_to(new_cur)

    def _close_current_tab(self):
        self._close_tab_by_index(self._cur)

    def _close_other_tabs(self):
        for i in reversed(range(len(self._tabs))):
            if i != self._cur:
                self._close_tab_by_index(i)

    def _rebuild_tab_list(self, menu):
        """Rebuild the per-tab list at the bottom of the タブ menu."""
        actions = menu.actions()
        # Find the last separator and remove actions after it
        sep_pos = max((i for i, a in enumerate(actions) if a.isSeparator()), default=None)
        if sep_pos is not None:
            for a in actions[sep_pos + 1:]:
                menu.removeAction(a)
        for i, state in enumerate(self._tabs):
            label  = state.title or "新規タブ"
            prefix = f"&{i+1} " if i < 9 else f"{i+1} "
            act    = QAction(prefix + label, self, checkable=True)
            act.setChecked(i == self._cur)
            act.triggered.connect(lambda _c, idx=i: self._switch_to(idx))
            menu.addAction(act)

    # ── navigation ────────────────────────────────────────────────────────────

    def _navigate_tab(self, state: TabState, url: str,
                      add_to_history: bool = True, post_data: bytes | None = None):
        if not url: return
        if add_to_history:
            state.history = state.history[:state.hist_idx + 1]
            state.history.append(url); state.hist_idx = len(state.history) - 1
        state.url = url
        if self._current_state() is state:
            self._update_title("読み込み中…")
        state.view.setPlainText("ページを読み込んでいます…")
        if state.fetcher and state.fetcher.isRunning():
            state.fetcher.terminate(); state.fetcher.wait()
        state.fetcher = Fetcher(url, post_data=post_data)
        state.fetcher.done.connect(
            lambda u, segs, forms, title, s=state: self._on_tab_done(s, u, segs, forms, title))
        state.fetcher.fail.connect(
            lambda msg, s=state: self._on_tab_fail(s, msg))
        state.fetcher.start()

    def _go_back_tab(self, state: TabState):
        if state.hist_idx > 0:
            state.hist_idx -= 1
            self._navigate_tab(state, state.history[state.hist_idx], add_to_history=False)

    def _go_forward_tab(self, state: TabState):
        if state.hist_idx < len(state.history) - 1:
            state.hist_idx += 1
            self._navigate_tab(state, state.history[state.hist_idx], add_to_history=False)

    def _on_tab_done(self, state: TabState, url: str, segs: list, forms: dict, title: str):
        state.url = url; state.title = title
        try: idx = self._tabs.index(state)
        except ValueError: return
        pending_scroll = state.scroll; state.scroll = 0
        state.view.load(segs, forms, self.settings.font_size)
        if pending_scroll > 0:
            QTimer.singleShot(60, lambda: state.view.verticalScrollBar().setValue(pending_scroll))
        if self._current_state() is state:
            self.settings.last_url = url; self.settings.save()
            self._update_title(title); state.view.setFocus()

    def _on_tab_fail(self, state: TabState, msg: str):
        try: self._tabs.index(state)
        except ValueError: return
        state.title = "エラー"
        state.view.setPlainText(f"ページを読み込めませんでした。\n\n{msg}")
        if self._current_state() is state:
            self._update_title("エラー")

    def _current_state(self) -> TabState | None:
        return self._tabs[self._cur] if 0 <= self._cur < len(self._tabs) else None

    # ── menu actions ──────────────────────────────────────────────────────────

    def _open_url(self):
        state = self._current_state()
        url, ok = QInputDialog.getText(
            self, "URLを開く", "URL を入力してください:", text=state.url if state else "")
        if ok and url.strip() and state:
            self._navigate_tab(state, url.strip())

    def _add_favorite(self):
        state = self._current_state()
        if not state or not state.url:
            QMessageBox.information(self, "strWeb", "ページが開かれていません。"); return
        name, ok = QInputDialog.getText(self, "お気に入りに追加", "名前:", text=state.title)
        if ok and name.strip():
            self.settings.favorites.append({"name": name.strip(), "url": state.url})
            self.settings.save(); self._rebuild_fav_menu()

    def _manage_favorites(self):
        if not self.settings.favorites:
            QMessageBox.information(self, "お気に入り", "お気に入りはまだありません。"); return
        dlg = FavoritesDialog(self.settings.favorites, self)
        if dlg.exec_() == QDialog.Accepted:
            self.settings.favorites = dlg.favorites()
            self.settings.save(); self._rebuild_fav_menu()

    def _rebuild_fav_menu(self):
        self._fav_menu.clear()
        a = QAction("お気に入りの管理(&O)…", self)
        a.triggered.connect(self._manage_favorites); self._fav_menu.addAction(a)
        if self.settings.favorites:
            self._fav_menu.addSeparator()
            for fav in self.settings.favorites:
                act = QAction(fav["name"], self)
                act.triggered.connect(
                    lambda _c, u=fav["url"]: (
                        self._navigate_tab(self._current_state(), u)
                        if self._current_state() else None))
                self._fav_menu.addAction(act)

    def _change_fontsize(self):
        size, ok = QInputDialog.getInt(
            self, "文字サイズ", "文字サイズ (pt):", self.settings.font_size, 6, 48, 1)
        if ok:
            self.settings.font_size = size; self.settings.save(); self._apply_font()

    def _set_title_mode(self, mode: str, menu):
        self.settings.title_mode = mode; self.settings.save()
        modes = [TITLE_MODE_PAGE, TITLE_MODE_STRWEB, TITLE_MODE_NOTEPAD]
        for act, m in zip(menu.actions(), modes): act.setChecked(m == mode)
        self._update_title(self._current_page_title)

    def _update_title(self, page_title: str):
        self._current_page_title = page_title
        mode = self.settings.title_mode
        if mode == TITLE_MODE_STRWEB:    self.setWindowTitle("strWeb")
        elif mode == TITLE_MODE_NOTEPAD: self.setWindowTitle("メモ帳")
        else: self.setWindowTitle(f"{page_title} - strWeb" if page_title else "strWeb")

    # ── save & quit ───────────────────────────────────────────────────────────

    def closeEvent(self, event):
        tabs_data = []
        for state in self._tabs:
            scroll = state.view.verticalScrollBar().value() if state.view else 0
            tabs_data.append({"url": state.url, "title": state.title, "scroll": scroll})
        self.settings.tabs        = tabs_data
        self.settings.current_tab = max(0, self._cur)
        self.settings.win_width   = self.width()
        self.settings.win_height  = self.height()
        self.settings.save()
        super().closeEvent(event)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("strWeb")
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
