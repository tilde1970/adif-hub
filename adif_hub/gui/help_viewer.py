"""Viewer for HILFE.md."""

from __future__ import annotations
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QVBoxLayout, QDialog


def _hilfe_path() -> Path | None:
    """Locate HILFE.md in dev tree and PyInstaller bundles."""
    import sys as _sys
    if hasattr(_sys, "_MEIPASS"):          # PyInstaller extraction dir
        p = Path(_sys._MEIPASS) / "HILFE.md"
        if p.exists():
            return p
    # Development: this file lives at adif_hub/gui/help_viewer.py
    p = Path(__file__).resolve().parent.parent.parent / "HILFE.md"
    if p.exists():
        return p
    return None


def _md_to_html(md: str) -> str:
    """Convert the Markdown subset used in HILFE.md to styled HTML."""
    import re
    import html as _h

    def esc(t: str) -> str:
        return _h.escape(t, quote=False)

    def inline(t: str) -> str:
        t = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t)
        t = re.sub(r'`([^`]+)`',
                   r'<code style="background:#2d2d2d;padding:1px 4px;'
                   r'border-radius:3px;font-family:monospace;">\1</code>', t)
        t = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', t)
        return t

    lines = md.splitlines()
    out: list[str] = []
    i = 0
    list_stack: list[str] = []

    def close_lists() -> None:
        while list_stack:
            out.append(f'</{list_stack.pop()}>')

    while i < len(lines):
        line = lines[i]

        # Fenced code block
        if line.startswith('```'):
            close_lists()
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].startswith('```'):
                code_lines.append(esc(lines[i]))
                i += 1
            i += 1
            out.append(
                '<pre style="background:#2d2d2d;color:#e0e0e0;padding:10px 14px;'
                'border-radius:4px;overflow-x:auto;font-family:monospace;'
                'font-size:12px;margin:6px 0;">'
                '<code>' + '\n'.join(code_lines) + '</code></pre>'
            )
            continue

        # Horizontal rule
        if re.match(r'^-{3,}\s*$', line) or re.match(r'^={3,}\s*$', line):
            close_lists()
            out.append('<hr style="border:none;border-top:1px solid #444;margin:10px 0;">')
            i += 1
            continue

        # Blockquote
        if line.startswith('>'):
            close_lists()
            content = line[1:].strip()
            out.append(
                '<blockquote style="border-left:4px solid #555;margin:6px 0;'
                'padding:4px 12px;color:#aaa;">'
                + inline(esc(content)) + '</blockquote>'
            )
            i += 1
            continue

        # ATX header
        m = re.match(r'^(#{1,4})\s+(.+?)(?:\s+#+)?$', line)
        if m:
            close_lists()
            level = len(m.group(1))
            text = m.group(2)
            anchor = re.sub(r'[\s]+', '-', re.sub(r'[^\w\s-]', '', text.lower()).strip())
            sizes = {1: '1.5em', 2: '1.25em', 3: '1.05em', 4: '1.0em'}
            margins = {1: '18px 0 6px', 2: '14px 0 5px', 3: '10px 0 3px', 4: '8px 0 2px'}
            border = 'border-bottom:1px solid #3a3a3a;padding-bottom:3px;' if level <= 2 else ''
            out.append(
                f'<h{level} id="{anchor}" style="font-size:{sizes[level]};'
                f'color:#d4d4d4;margin:{margins[level]};{border}">'
                f'{inline(esc(text))}</h{level}>'
            )
            i += 1
            continue

        # GFM table (look-ahead: next line is a separator)
        if '|' in line and i + 1 < len(lines) and re.match(r'^[\s|:\-]+$', lines[i + 1]):
            close_lists()
            headers = [c.strip() for c in line.strip().strip('|').split('|')]
            out.append(
                '<table style="border-collapse:collapse;width:100%;'
                'margin:8px 0;font-size:12px;">'
                '<thead><tr>'
            )
            for h in headers:
                out.append(
                    f'<th style="border:1px solid #444;padding:4px 10px;'
                    f'text-align:left;background:#2a2a2a;color:#ccc;">'
                    f'{inline(esc(h))}</th>'
                )
            out.append('</tr></thead><tbody>')
            i += 2
            while i < len(lines) and '|' in lines[i] and lines[i].strip():
                cells = [c.strip() for c in lines[i].strip().strip('|').split('|')]
                bg = '#1e1e1e' if (i % 2 == 0) else '#232323'
                out.append('<tr>')
                for c in cells:
                    out.append(
                        f'<td style="border:1px solid #444;padding:3px 10px;'
                        f'background:{bg};">{inline(esc(c))}</td>'
                    )
                out.append('</tr>')
                i += 1
            out.append('</tbody></table>')
            continue

        # Unordered list
        m = re.match(r'^\s*[-*+]\s+(.+)$', line)
        if m:
            if not list_stack or list_stack[-1] != 'ul':
                if list_stack:
                    out.append(f'</{list_stack.pop()}>')
                out.append('<ul style="margin:4px 0;padding-left:1.6em;">')
                list_stack.append('ul')
            out.append(f'<li style="margin:2px 0;">{inline(esc(m.group(1)))}</li>')
            i += 1
            continue

        # Ordered list
        m = re.match(r'^\s*\d+[.)]\s+(.+)$', line)
        if m:
            if not list_stack or list_stack[-1] != 'ol':
                if list_stack:
                    out.append(f'</{list_stack.pop()}>')
                out.append('<ol style="margin:4px 0;padding-left:1.6em;">')
                list_stack.append('ol')
            out.append(f'<li style="margin:2px 0;">{inline(esc(m.group(1)))}</li>')
            i += 1
            continue

        # Empty line
        if not line.strip():
            close_lists()
            i += 1
            continue

        # Paragraph
        close_lists()
        out.append(f'<p style="margin:2px 0;">{inline(esc(line))}</p>')
        i += 1

    close_lists()
    return '\n'.join(out)


class HelpViewerDialog(QDialog):
    """Non-modal, scrollable help viewer for HILFE.md."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ADIF Hub — Bedienungsanleitung")
        self.setMinimumSize(820, 600)
        self.resize(980, 720)
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowMinimizeButtonHint |
            Qt.WindowType.WindowCloseButtonHint
        )

        from PyQt6.QtWidgets import QTextBrowser
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._browser = QTextBrowser()
        self._browser.setOpenExternalLinks(True)
        self._browser.setStyleSheet(
            "QTextBrowser { background:#1e1e1e; color:#d4d4d4; "
            "font-family: sans-serif; font-size: 13px; "
            "padding: 16px; border: none; }"
        )
        layout.addWidget(self._browser)

        md_path = _hilfe_path()
        if md_path:
            try:
                md = md_path.read_text(encoding="utf-8", errors="replace")
                html_body = _md_to_html(md)
                self._browser.setHtml(
                    '<html><head><style>'
                    'body{background:#1e1e1e;color:#d4d4d4;font-family:sans-serif;'
                    'font-size:13px;line-height:1.5;}'
                    'a{color:#4a9eff;}'
                    'code{font-family:monospace;}'
                    '</style></head><body>'
                    + html_body +
                    '</body></html>'
                )
            except OSError as exc:
                self._browser.setPlainText(
                    f"Hilfedatei konnte nicht geladen werden:\n{exc}"
                )
        else:
            self._browser.setPlainText("Hilfedatei (HILFE.md) nicht gefunden.")
