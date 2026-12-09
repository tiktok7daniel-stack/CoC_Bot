"""Clash Farmer Ultimate look: two palettes (light, dark) over the app's design tokens, and the shell's style sheet.

The whole app reads its colours from ``qt_ui.theme.TOKENS`` (one dict, imported by reference everywhere). ``apply``
rewrites that dict in place before any window is built, so the screens kept from the classic window (Live, Training,
FirstLight, CRForge, Logs) take the same palette as the new pages. The palette is chosen once per window build;
changing it rebuilds the window (``UltimateWindow.set_theme``).

Identity: field green (the farm) with crown gold, on quiet slate (dark) or paper (light) surfaces. No other
product's colours, logo or artwork.
"""
from ..theme import TOKENS

GOLD = "#E0A526"

PALETTES = {
    "dark": {
        "void": "#0B1015", "void2": "#0F151B", "glass": "rgba(20, 28, 36, 0.96)", "glass_solid": "#141C24",
        "glass2": "#1B252F", "glass3": "#243240", "surface_elevated": "#18212A", "card_top": "rgba(255,255,255,0.03)",
        "border": "rgba(255, 255, 255, 0.08)", "border_hover": "rgba(47, 191, 113, 0.55)", "border_solid": "#263341",
        "text": "#EEF2F6", "muted": "#9AA8B6", "dim": "#6B7A89",
        "accent": "#2FBF71", "accent_hi": "#45D486", "accent_lo": "#239A5A", "on_accent": "#06140C",
        "accent_bg": "rgba(47, 191, 113, 0.14)",
    },
    "light": {
        "void": "#E9EDF1", "void2": "#F6F8FA", "glass": "rgba(255, 255, 255, 0.97)", "glass_solid": "#FFFFFF",
        "glass2": "#F1F4F7", "glass3": "#E4E9EE", "surface_elevated": "#FFFFFF", "card_top": "rgba(255,255,255,0)",
        "border": "rgba(15, 23, 42, 0.10)", "border_hover": "rgba(31, 157, 92, 0.55)", "border_solid": "#D7DEE5",
        "text": "#111827", "muted": "#4B5563", "dim": "#8A94A3",
        "accent": "#1F9D5C", "accent_hi": "#22B067", "accent_lo": "#17804A", "on_accent": "#FFFFFF",
        "accent_bg": "rgba(31, 157, 92, 0.12)",
    },
}


def apply(mode):
    """Rewrite TOKENS for 'light' or 'dark'. Accent aliases of the classic palette follow the new accent."""
    p = PALETTES["light" if mode == "light" else "dark"]
    TOKENS.update(p)
    for alias in ("crimson", "violet", "purple", "nav_from", "gold"):
        TOKENS[alias] = p["accent"]
    for alias in ("crimson_hi", "fuchsia"):
        TOKENS[alias] = p["accent_hi"]
    for alias in ("crimson_lo", "nav_to"):
        TOKENS[alias] = p["accent_lo"]
    TOKENS["crimson_bg"] = p["accent_bg"]
    TOKENS["crimson_glow"] = p["accent_bg"]
    TOKENS["crown"] = GOLD
    return p


def shell_qss(p):
    """Style of the new shell's own widgets (object names start with 'u')."""
    return f"""
    QWidget#uRoot {{ background: {p['void']}; }}
    QWidget#uSide {{ background: {p['glass_solid']}; border-right: 1px solid {p['border_solid']}; }}
    QWidget#uMain {{ background: {p['void2']}; }}
    QLabel#uBrand {{ color: {p['text']}; font-size: 16pt; font-weight: 700; }}
    QLabel#uBrandSub {{ color: {p['muted']}; font-size: 9pt; }}
    QLabel#uSection {{ color: {p['dim']}; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
    QPushButton#uNav {{ text-align: left; padding: 6px 12px; border: none; border-radius: 9px;
                        color: {p['muted']}; background: transparent; font-size: 10.5pt; }}
    QPushButton#uNav:hover {{ background: {p['glass2']}; color: {p['text']}; }}
    QPushButton#uNav:checked {{ background: {p['accent_bg']}; color: {p['text']}; font-weight: 600; }}
    QLabel#uCrumb {{ color: {p['muted']}; font-size: 11pt; }}
    QLabel#uTitle {{ color: {p['text']}; font-size: 20pt; font-weight: 700; }}
    QLabel#uSub {{ color: {p['muted']}; font-size: 10pt; }}
    QLabel#uH2 {{ color: {p['text']}; font-size: 12.5pt; font-weight: 650; }}
    QLabel#uText {{ color: {p['text']}; }}
    QLabel#uMuted {{ color: {p['muted']}; }}
    QLabel#uDim {{ color: {p['dim']}; font-size: 9pt; }}
    QLabel#uStatusName {{ color: {p['text']}; }}
    QLabel#uStatusValue {{ color: {p['muted']}; font-family: 'JetBrains Mono', Consolas; font-size: 9pt; }}
    QFrame#uCard {{ background: {p['glass_solid']}; border: 1px solid {p['border_solid']}; border-radius: 14px; }}
    QFrame#uInset {{ background: {p['glass2']}; border: 1px solid {p['border_solid']}; border-radius: 10px; }}
    QPushButton#uPrimary {{ background: {p['accent']}; color: {p['on_accent']}; border: none; border-radius: 10px;
                            padding: 10px 22px; font-weight: 700; font-size: 11pt; }}
    QPushButton#uPrimary:hover {{ background: {p['accent_hi']}; }}
    QPushButton#uPrimary:disabled {{ background: {p['glass3']}; color: {p['dim']}; }}
    QPushButton#uGhost {{ background: {p['glass_solid']}; color: {p['text']}; border: 1px solid {p['border_solid']};
                          border-radius: 9px; padding: 8px 14px; }}
    QPushButton#uGhost:hover {{ background: {p['glass2']}; }}
    QPushButton#uGhost:checked {{ background: {p['accent_bg']}; border-color: {p['accent']}; }}
    QPushButton#uGhost:disabled {{ color: {p['dim']}; }}
    QPushButton#uDanger {{ background: #DC2626; color: white; border: none; border-radius: 10px; padding: 10px 18px;
                           font-weight: 700; }}
    QPushButton#uDanger:hover {{ background: #EF4444; }}
    QPushButton#uTab {{ background: transparent; color: {p['muted']}; border: none; border-radius: 8px;
                        padding: 7px 14px; }}
    QPushButton#uTab:checked {{ background: {p['glass_solid']}; color: {p['text']}; font-weight: 600;
                                border: 1px solid {p['border_solid']}; }}
    QFrame#uTabs {{ background: {p['glass2']}; border-radius: 10px; }}
    QLabel#uPill {{ background: {p['accent_bg']}; color: {p['accent']}; border-radius: 9px; padding: 2px 9px;
                    font-size: 8.5pt; font-weight: 700; }}
    QLabel#uPillWarn {{ background: rgba(245,158,11,0.14); color: #D97706; border-radius: 9px; padding: 2px 9px;
                        font-size: 8.5pt; font-weight: 700; }}
    QLabel#uPillBad {{ background: rgba(239,68,68,0.14); color: #DC2626; border-radius: 9px; padding: 2px 9px;
                       font-size: 8.5pt; font-weight: 700; }}
    QLabel#uPillMute {{ background: {p['glass2']}; color: {p['muted']}; border-radius: 9px; padding: 2px 9px;
                        font-size: 8.5pt; }}
    QLineEdit#uSearch, QComboBox#uCombo, QSpinBox#uSpin {{ background: {p['glass_solid']}; color: {p['text']};
        border: 1px solid {p['border_solid']}; border-radius: 9px; padding: 7px 10px; min-height: 22px; }}
    QComboBox#uCombo QAbstractItemView {{ background: {p['glass_solid']}; color: {p['text']};
        selection-background-color: {p['accent_bg']}; selection-color: {p['text']}; }}
    QTableWidget#uTable {{ background: {p['glass_solid']}; color: {p['text']}; border: 1px solid {p['border_solid']};
        border-radius: 12px; gridline-color: {p['border_solid']}; alternate-background-color: {p['glass2']};
        selection-background-color: {p['accent_bg']}; selection-color: {p['text']}; }}
    QHeaderView::section {{ background: {p['glass2']}; color: {p['muted']}; border: none; padding: 7px;
                            font-weight: 600; }}
    QScrollArea#uScroll {{ background: transparent; border: none; }}
    QWidget#uScrollBody {{ background: transparent; }}
    """
