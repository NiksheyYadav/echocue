import sys
from pathlib import Path

from PyQt6.QtCore import (
    QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, QUrl, QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QDesktopServices, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
)
from PyQt6.QtWidgets import (
    QAbstractButton, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSizeGrip, QSlider, QTextBrowser, QVBoxLayout, QWidget,
)

NVIDIA_KEYS_URL = "https://build.nvidia.com/settings/api-keys"
_BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
CHEVRON = (_BASE / "assets" / "chevron.png").as_posix()
LLM_MODELS = ("meta/llama-3.1-8b-instruct", "meta/llama-3.3-70b-instruct")
STT_MODELS = (("tiny.en", "Fastest"), ("base.en", "Balanced"), ("small.en", "Most accurate, slower"))
DEVICES = (("auto", "Auto (GPU if available)"), ("gpu", "GPU (NVIDIA)"), ("cpu", "CPU"))
MARGIN = 18  # transparent margin that holds the soft shadow
RADIUS = 30
QWIDGETSIZE_MAX = 16777215

# iOS system colours (dark appearance)
BLUE, GREEN, ORANGE, RED, TEAL, GRAY = "#0A84FF", "#30D158", "#FF9F0A", "#FF453A", "#64D2FF", "#8E8E93"
STATUS_COLORS = {"Listening": GREEN, "Thinking": ORANGE, "Paused": GRAY, "Error": RED, "Loading": TEAL}

GUIDE_HTML = (
    "<div style='font-size:14px;font-weight:600;letter-spacing:-0.2px'>Get your free NVIDIA NIM API key</div>"
    "<ol style='margin:6px 0 6px -16px;color:#EBEBF5'>"
    "<li>Tap <b>Open NVIDIA site</b> below (<span style='color:#64D2FF'>build.nvidia.com</span>).</li>"
    "<li>Sign in, or create a free NVIDIA account (you may need to verify your email or phone).</li>"
    "<li>Open <b>API Keys</b> and choose <b>Generate API Key</b> (also called <i>Generate Personal Key</i>). "
    "Give it a name and an expiry.</li>"
    "<li>Copy the key. It starts with <code>nvapi-</code>.</li>"
    "<li>Paste it below and press <b>Save &amp; use</b>.</li>"
    "</ol>"
    "<span style='color:#8E8E93;font-size:11px'>Each person uses their own key. It is stored only on this PC. "
    "NVIDIA may rearrange its pages; the steps stay the same.</span>"
)

FONT = '"Segoe UI Variable Text", "Segoe UI", sans-serif'
STYLE = f"""
QWidget {{ color: #FFFFFF; font-family: {FONT}; font-size: 13px; }}
QLabel {{ background: transparent; }}
#status {{ background: rgba(120,120,128,0.24); border-radius: 15px; }}
#bubble {{ background: rgba(120,120,128,0.26); border-radius: 18px; }}
#caption {{ color: #8E8E93; font-size: 10px; font-weight: 600; }}
#heardtxt {{ color: #EBEBF5; font-size: 13px; }}
#footer {{ color: #8E8E93; font-family: Consolas, monospace; font-size: 11px; }}
#guide {{ background: rgba(10,132,255,0.16); border-radius: 20px; }}
#guide QLabel {{ color: #EBEBF5; }}
QPushButton {{ background: rgba(120,120,128,0.30); color: #FFFFFF; border: none; border-radius: 17px;
               padding: 0 14px; min-height: 34px; font-weight: 600; }}
QPushButton:hover {{ background: rgba(120,120,128,0.42); }}
QPushButton:pressed {{ background: rgba(120,120,128,0.58); }}
QPushButton:checked {{ background: rgba(10,132,255,0.34); color: #64B5FF; }}
QPushButton#primary {{ background: {BLUE}; color: #FFFFFF; }}
QPushButton#primary:hover {{ background: #3395FF; }}
QPushButton#primary:pressed {{ background: #0066CC; }}
QComboBox {{ background: rgba(120,120,128,0.24); border: 1.5px solid transparent; border-radius: 14px; padding: 7px 34px 7px 12px; min-height: 20px; }}
QComboBox:focus, QComboBox:on {{ border: 1.5px solid {BLUE}; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ image: url({CHEVRON}); width: 14px; height: 14px; }}
QComboBox QAbstractItemView {{ background: #2C2C2E; color: #FFFFFF; border: 1px solid rgba(255,255,255,0.12); border-radius: 12px;
                               padding: 4px; outline: 0; selection-background-color: {BLUE}; }}
QPushButton#round {{ border-radius: 15px; min-height: 30px; max-height: 30px; min-width: 30px; max-width: 30px; padding: 0; font-size: 14px; }}
QLineEdit, QPlainTextEdit {{ background: rgba(120,120,128,0.24); border: 1.5px solid transparent; border-radius: 14px;
                            padding: 8px 12px; selection-background-color: {BLUE}; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 1.5px solid {BLUE}; }}
QTextBrowser {{ background: transparent; border: none; font-size: 15px; selection-background-color: {BLUE}; }}
QSlider::groove:horizontal {{ height: 4px; background: rgba(120,120,128,0.45); border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: rgba(255,255,255,0.85); border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 18px; height: 18px; margin: -7px 0; background: #FFFFFF; border-radius: 9px; }}
QScrollBar:vertical {{ width: 8px; background: transparent; margin: 2px; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,0.28); border-radius: 3px; min-height: 28px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical, QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ height: 0; background: none; }}
"""


class RootFrame(QFrame):
    """The glass material: layered gradient fill + a bright specular top edge."""

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, RADIUS, RADIUS)
        fill = QLinearGradient(0, 0, 0, self.height())
        fill.setColorAt(0, QColor(58, 58, 62, 236))
        fill.setColorAt(1, QColor(24, 24, 27, 244))
        p.fillPath(path, fill)
        edge = QLinearGradient(0, 0, 0, self.height())
        edge.setColorAt(0, QColor(255, 255, 255, 110))
        edge.setColorAt(0.3, QColor(255, 255, 255, 28))
        edge.setColorAt(1, QColor(255, 255, 255, 14))
        p.setPen(QPen(QBrush(edge), 1))
        p.drawPath(path)


class Switch(QAbstractButton):
    """iOS-style toggle. The knob animates from its live position (interruptible)."""

    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(51, 31)
        self._p = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(300)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_p)
        self.toggled.connect(self._go)

    def _set_p(self, v):
        self._p = float(v)
        self.update()

    def _go(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._p)  # presentation value, not the old target
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def set_instant(self, on):
        self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(False)
        self._p = 1.0 if on else 0.0
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        off, on = QColor(120, 120, 128, 110), QColor(48, 209, 88)
        t = self._p
        col = QColor(
            int(off.red() + (on.red() - off.red()) * t), int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t), int(off.alpha() + (255 - off.alpha()) * t),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(0, 0, 51, 31), 15.5, 15.5)
        d = 27
        x = 2 + (51 - 4 - d) * t
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QPointF(x + d / 2, 31 / 2 + 1.5), d / 2, d / 2)
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QPointF(x + d / 2, 31 / 2), d / 2, d / 2)


class DragBar(QWidget):
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle:
                handle.startSystemMove()


class Overlay(QWidget):
    listen_toggled = pyqtSignal()
    ask_clicked = pyqtSignal()
    clear_clicked = pyqtSignal()
    settings_saved = pyqtSignal(str, str, str, str)  # api_key, answer model, speech model, device
    quit_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setWindowTitle("EchoCue")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(STYLE)
        self.resize(500, 640)
        self.setMinimumSize(380, 340)

        self._md = ""
        self._stt = self._ttft = self._total = None
        self._target_opacity = 0.97
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        root = RootFrame()
        outer.addWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(18, 14, 18, 10)
        lay.setSpacing(10)

        # top bar: status capsule, opacity, gear, close
        self.bar = DragBar()
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        cap = QFrame(objectName="status")
        cl = QHBoxLayout(cap)
        cl.setContentsMargins(12, 6, 14, 6)
        cl.setSpacing(8)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        self.status_lbl = QLabel("Loading")
        f = QFont(self.status_lbl.font())
        f.setWeight(QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -0.2)
        self.status_lbl.setFont(f)
        cl.addWidget(self.dot)
        cl.addWidget(self.status_lbl)
        bar.addWidget(cap)
        bar.addStretch()
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(35, 100)
        self.opacity.setValue(97)
        self.opacity.setFixedWidth(84)
        self.opacity.setToolTip("Opacity")
        self.opacity.valueChanged.connect(self._set_opacity)
        self.gear = QPushButton("⚙", objectName="round")
        self.gear.setCheckable(True)
        self.gear.setToolTip("Settings (API key, model)")
        self.gear.toggled.connect(lambda on: self._panel(self.settings_box, on))
        close = QPushButton("✕", objectName="round")
        close.setToolTip("Quit EchoCue")
        close.clicked.connect(self.quit_requested)
        for w in (self.opacity, self.gear, close):
            bar.addWidget(w)
        lay.addWidget(self.bar)

        # setup guide card
        self.guide_box = QFrame(objectName="guide")
        gb = QVBoxLayout(self.guide_box)
        gb.setContentsMargins(16, 14, 16, 14)
        gb.setSpacing(10)
        guide = QLabel(GUIDE_HTML)
        guide.setTextFormat(Qt.TextFormat.RichText)
        guide.setWordWrap(True)
        open_site = QPushButton("Open NVIDIA site", objectName="primary")
        open_site.setToolTip(NVIDIA_KEYS_URL)
        open_site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(NVIDIA_KEYS_URL)))
        gb.addWidget(guide)
        gb.addWidget(open_site, 0, Qt.AlignmentFlag.AlignLeft)
        self.guide_box.setMaximumHeight(0)
        self.guide_box.hide()
        lay.addWidget(self.guide_box)

        # settings panel
        self.settings_box = QWidget()
        sb = QVBoxLayout(self.settings_box)
        sb.setContentsMargins(0, 0, 0, 0)
        sb.setSpacing(8)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Your NVIDIA API key (nvapi-...)")
        self.model_edit = QComboBox()  # answer (LLM) model: pick a preset or type any NVIDIA NIM model id
        self.model_edit.setEditable(True)
        self.model_edit.addItems(LLM_MODELS)
        self.model_edit.lineEdit().setPlaceholderText("e.g. meta/llama-3.1-8b-instruct")
        self.stt_combo = QComboBox()
        for name, hint in STT_MODELS:
            self.stt_combo.addItem(f"{name}  ·  {hint}", name)
        self.dev_combo = QComboBox()
        for key, label in DEVICES:
            self.dev_combo.addItem(label, key)
        save = QPushButton("Save && use", objectName="primary")
        save.clicked.connect(
            lambda: self.settings_saved.emit(
                self.key_edit.text().strip(), self.model_edit.currentText().strip(),
                self.stt_combo.currentData(), self.dev_combo.currentData(),
            )
        )
        self.key_state = QLabel("", objectName="caption")
        self.key_state.setStyleSheet("font-weight: 400; font-size: 11px;")

        def cap(text):
            return QLabel(text, objectName="caption")

        sb.addWidget(cap("NVIDIA API KEY"))
        sb.addWidget(self.key_edit)
        sb.addWidget(cap("ANSWER MODEL (type any NVIDIA NIM model id)"))
        sb.addWidget(self.model_edit)
        row = QHBoxLayout()
        row.setSpacing(8)
        col1, col2 = QVBoxLayout(), QVBoxLayout()
        col1.setSpacing(4)
        col2.setSpacing(4)
        col1.addWidget(cap("SPEECH MODEL"))
        col1.addWidget(self.stt_combo)
        col2.addWidget(cap("COMPUTE"))
        col2.addWidget(self.dev_combo)
        row.addLayout(col1, 1)
        row.addLayout(col2, 1)
        sb.addLayout(row)
        foot_row = QHBoxLayout()
        foot_row.addWidget(self.key_state, 1)
        foot_row.addWidget(save)
        sb.addLayout(foot_row)
        self.settings_box.setMaximumHeight(0)
        self.settings_box.hide()
        lay.addWidget(self.settings_box)

        # context box
        self.context = QPlainTextEdit()
        self.context.setPlaceholderText("Context: role, company, meeting topic, resume highlights...")
        self.context.setMinimumHeight(0)
        self.context.setMaximumHeight(0)
        self.context.hide()
        lay.addWidget(self.context)

        # heard bubble (like a received message)
        self.heard_box = QFrame(objectName="bubble")
        hb = QVBoxLayout(self.heard_box)
        hb.setContentsMargins(14, 8, 14, 10)
        hb.setSpacing(2)
        self.heard_cap = QLabel("THEY SAID", objectName="caption")
        self.heard = QLabel("", objectName="heardtxt")
        self.heard.setWordWrap(True)
        hb.addWidget(self.heard_cap)
        hb.addWidget(self.heard)
        self.heard_box.hide()
        lay.addWidget(self.heard_box)

        # answer
        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(False)
        self.view.document().setDefaultStyleSheet(
            "pre, code { font-family: Consolas, 'Cascadia Mono', monospace; color: #64D2FF; }"
        )
        self.view.setMarkdown("*Play a question through your speakers, or press Ask Now.*")
        lay.addWidget(self.view, 1)

        # buttons
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.listen_btn = QPushButton("Pause")
        self.listen_btn.clicked.connect(self.listen_toggled)
        self.ctx_btn = QPushButton("Context")
        self.ctx_btn.setCheckable(True)
        self.ctx_btn.toggled.connect(lambda on: self._panel(self.context, on, fixed=92))
        self.setup_btn = QPushButton("Setup")
        self.setup_btn.setCheckable(True)
        self.setup_btn.setToolTip("How to get your NVIDIA NIM API key")
        self.setup_btn.toggled.connect(self._toggle_setup)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.clear_clicked)
        ask = QPushButton("Ask Now", objectName="primary")
        ask.clicked.connect(self.ask_clicked)
        for w in (self.listen_btn, self.ctx_btn, self.setup_btn, clear):
            btns.addWidget(w)
        btns.addStretch()
        btns.addWidget(ask)
        lay.addLayout(btns)

        # footer: latency, auto switch, grip
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.footer = QLabel("", objectName="footer")
        auto_lbl = QLabel("Auto")
        auto_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #EBEBF5;")
        self.auto = Switch()
        self.auto.set_instant(True)
        self.auto.setToolTip("Answer automatically after each detected question")
        foot.addWidget(self.footer, 1)
        foot.addWidget(auto_lbl)
        foot.addWidget(self.auto)
        foot.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        lay.addLayout(foot)

        self.set_status("Loading", "Starting...")
        self._update_footer()

    # ---- materials / motion ----
    def paintEvent(self, e):
        """Soft layered shadow: a big surface gets a deeper, wider shadow."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(MARGIN):
            a = int(13 * (1 - i / MARGIN) ** 2)
            p.setBrush(QColor(0, 0, 0, a))
            r = QRectF(MARGIN - i, MARGIN - i + 4, self.width() - 2 * (MARGIN - i), self.height() - 2 * (MARGIN - i))
            p.drawRoundedRect(r, RADIUS + i, RADIUS + i)

    def showEvent(self, e):
        super().showEvent(e)
        self._fade.stop()
        self._fade.setDuration(260)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(self._target_opacity)
        self._fade.start()

    def _set_opacity(self, v):
        self._target_opacity = v / 100
        self._fade.stop()
        self.setWindowOpacity(self._target_opacity)

    def _panel(self, w, show, fixed=None):
        """Expand/collapse a panel, animating from its live height so it can be interrupted."""
        old = getattr(w, "_anim", None)
        if old is not None:
            old.stop()
        start = w.height() if w.isVisible() else 0
        if show:
            lay = w.layout()
            if fixed:
                target = fixed
            else:
                width = max(240, self.width() - 2 * MARGIN - 36)
                th = lay.totalHeightForWidth(width) if lay is not None and lay.hasHeightForWidth() else 0
                target = max(w.sizeHint().height(), th) + 8
            w.setMaximumHeight(start)
            w.show()
        else:
            target = 0
        anim = QPropertyAnimation(w, b"maximumHeight", w)
        anim.setDuration(340)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(start)
        anim.setEndValue(target)
        # grow/shrink the window together with the panel so nothing gets squeezed
        base_h = self.height()
        anim.valueChanged.connect(lambda v: self.resize(self.width(), max(self.minimumHeight(), base_h + int(v) - start)))

        def done():
            if show:
                w.setMaximumHeight(fixed if fixed else QWIDGETSIZE_MAX)
            else:
                w.hide()

        anim.finished.connect(done)
        w._anim = anim
        anim.start()

    # ---- status / footer ----
    def set_status(self, state: str, detail: str = ""):
        color = STATUS_COLORS.get(state, GRAY)
        self.dot.setStyleSheet(f"background: {color}; border-radius: 5px;")
        self.status_lbl.setText(f"{state} · {detail}" if detail else state)

    def set_latency(self, stt=None, ttft=None, total=None):
        if stt is not None:
            self._stt = stt
        if ttft is not None:
            self._ttft = ttft
        if total is not None:
            self._total = total
        self._update_footer()

    def _update_footer(self):
        f = lambda v: "--" if v is None else v
        self.footer.setText(f"STT: {f(self._stt)}ms | TTFT: {f(self._ttft)}ms | Total: {f(self._total)}ms")

    def reset_llm_latency(self):
        self._ttft = self._total = None
        self._update_footer()

    # ---- answer area ----
    def set_answer(self, md: str):
        self._md = md
        self._render()

    def append_token(self, tok: str):
        self._md += tok
        if not self._timer.isActive():
            self._timer.start(60)

    def flush(self):
        self._timer.stop()
        self._render()

    def clear_answer(self):
        self._timer.stop()
        self._md = ""
        self.view.clear()

    def _render(self):
        self.view.setMarkdown(self._md)
        sb = self.view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def set_heard(self, text: str, note: bool = False):
        self.heard_cap.setText("STATUS" if note else "THEY SAID")
        self.heard.setText(text)
        self.heard_box.setVisible(bool(text))

    # ---- misc accessors ----
    def set_listening_button(self, listening: bool):
        self.listen_btn.setText("Pause" if listening else "Listen")

    def context_text(self) -> str:
        return self.context.toPlainText()

    def set_context(self, text: str):
        self.context.setPlainText(text)

    def auto_enabled(self) -> bool:
        return self.auto.isChecked()

    def set_auto(self, on: bool):
        self.auto.set_instant(on)

    def set_model(self, model: str):
        i = self.model_edit.findText(model)
        if i >= 0:
            self.model_edit.setCurrentIndex(i)
        else:
            self.model_edit.setCurrentText(model)

    def set_stt_model(self, name: str):
        i = self.stt_combo.findData(name)
        if i >= 0:
            self.stt_combo.setCurrentIndex(i)

    def set_device(self, pref: str):
        i = self.dev_combo.findData(pref)
        if i >= 0:
            self.dev_combo.setCurrentIndex(i)

    def set_key_state(self, text: str):
        self.key_state.setText(text)

    def open_settings(self):
        self.gear.setChecked(True)

    def _toggle_setup(self, on: bool):
        self._panel(self.guide_box, on)
        self.gear.setChecked(on)

    def open_setup(self):
        self.setup_btn.setChecked(True)
