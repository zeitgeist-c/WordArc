"""WordArc's application-wide light/dark theme service."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from PyQt6.QtGui import QColor, QPalette
from brand import brand_asset


class ThemeMode(str, Enum):
    DARK = "dark"
    LIGHT = "light"


@dataclass(frozen=True)
class Palette:
    mode: str
    window: str
    surface: str
    surface_alt: str
    border: str
    text: str
    muted: str
    violet: str
    cyan: str
    hover: str
    selected: str
    danger: str
    warning: str
    success: str
    primary: str
    primary_hover: str
    primary_pressed: str
    danger_fill: str
    chip_bg: str


DARK = Palette(
    "dark",
    "#101116",   # window: deep obsidian-slate canvas
    "#181A22",   # surface: elevated card / rail surface
    "#222531",   # surface_alt: inputs, secondary buttons, nested wells
    "#2E3242",   # border: crisp 1px hairlines
    "#F2F4F8",   # text: high-contrast soft white
    "#8E95A8",   # muted: legible secondary slate
    "#9D84FF",   # violet: luminous focus & accent
    "#56CCF2",   # cyan: distinct secondary channel / busy accent
    "#282C3B",   # hover: subtle surface lift
    "#2B2545",   # selected: refined violet-tinted active state
    "#FF6B7A",   # danger: clear error/destructive ink
    "#F5B84B",   # warning: warm amber
    "#3DD68C",   # success: crisp emerald
    "#6D4AFF",   # primary: signature WordArc electric violet
    "#7757FF",   # primary_hover: luminous hover lift (WCAG AA on white)
    "#5636D9",   # primary_pressed: grounded press state
    "#D93654",   # danger_fill: solid destructive hover fill
    "#241F3A",   # chip_bg: soft violet chip backdrop
)
LIGHT = Palette(
    "light",
    "#F3F5F9",   # window: clean cool-neutral Windows 11 canvas
    "#FFFFFF",   # surface: pure white elevated cards
    "#F6F8FC",   # surface_alt: subtle recessed inputs & secondary buttons
    "#DCE1EC",   # border: crisp neutral hairline
    "#161B26",   # text: deep ink for high contrast
    "#5F687B",   # muted: balanced slate gray
    "#6D4AFF",   # violet: signature electric violet
    "#0891B2",   # cyan: refined teal-cyan
    "#EBF0F7",   # hover: gentle slate wash
    "#EFEAFF",   # selected: soft violet wash
    "#D92D4B",   # danger: crisp crimson
    "#B86E00",   # warning: accessible amber
    "#12805C",   # success: accessible emerald
    "#6D4AFF",   # primary: signature WordArc electric violet
    "#5B38EB",   # primary_hover: deeper violet hover (no abrupt hue shift)
    "#4B2BC7",   # primary_pressed: grounded press state
    "#D92D4B",   # danger_fill: solid destructive hover fill
    "#F2EEFF",   # chip_bg: delicate violet chip backdrop
)


def normalize(mode) -> ThemeMode:
    if isinstance(mode, ThemeMode):
        return mode
    try:
        return ThemeMode(str(mode or "dark"))
    except ValueError:
        return ThemeMode.DARK


def resolve(mode) -> ThemeMode:
    # Only dark and light exist; anything else (including the retired
    # "system" value in old configs) falls back to dark via normalize.
    return normalize(mode)


def palette(mode=None) -> Palette:
    selected = resolve(mode or ThemeManager.selected_mode)
    return DARK if selected == ThemeMode.DARK else LIGHT


def _mix(base: str, accent: str, ratio: float) -> str:
    """A solid colour part way between two palette entries.

    Qt's stylesheets read an ``rgba()`` alpha as a 0-255 integer, so a tint is
    pre-blended onto whatever actually sits behind it instead.
    """
    first, second = QColor(base), QColor(accent)
    return QColor(
        round(first.red() + (second.red() - first.red()) * ratio),
        round(first.green() + (second.green() - first.green()) * ratio),
        round(first.blue() + (second.blue() - first.blue()) * ratio),
    ).name()


def stylesheet(colors: Palette) -> str:
    subtle_border = _mix(colors.surface, colors.border, 0.72)
    danger_border = _mix(colors.border, colors.danger, 0.40)
    save_bg = _mix(colors.surface, colors.primary, 0.14 if colors.mode == "dark" else 0.08)
    save_border = _mix(colors.border, colors.violet, 0.65)
    save_hover_bg = colors.primary
    input_hover_bg = _mix(colors.surface_alt, colors.violet, 0.08)
    return f"""
    * {{
        font-family: "Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI";
        font-size: 10pt;
        color: {colors.text};
    }}
    QDialog, QMainWindow, QWidget#settingsRoot {{
        background: {colors.window};
    }}
    QLabel#brandName {{
        font-size: 14.5pt;
        font-weight: 700;
        letter-spacing: -0.2px;
    }}
    QFrame#headerRule {{
        background: {colors.border};
        border: 0;
    }}
    QLabel#muted, QLabel#pageDescription, QLabel#cardDescription {{
        color: {colors.muted};
    }}
    QLabel#pageDescription {{
        font-size: 10pt;
        padding: 2px 0;
    }}
    QLabel#statValue {{
        font-size: 18pt;
        font-weight: 700;
        color: {colors.text};
    }}
    QLabel#recordStatus {{
        color: {colors.muted};
        font-size: 9.5pt;
        font-weight: 600;
        padding: 2px 2px 4px 2px;
    }}
    QWidget#tabCard, QWidget#pageCard {{
        background: transparent;
        border: 0;
    }}
    QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}

    /* ---- Navigation rails ---- */
    QListWidget#navRail {{
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 12px;
        padding: 6px;
        outline: 0;
    }}
    QListWidget#navRail:hover {{
        background: {colors.surface};
        border-color: {colors.border};
    }}
    QListWidget#navRail::item {{
        padding: 9px 12px;
        margin: 2px 0;
        border-radius: 8px;
        border-left: 3px solid transparent;
        color: {colors.muted};
        font-weight: 500;
    }}
    QListWidget#navRail::item:hover {{
        background: {colors.hover};
        color: {colors.text};
    }}
    QListWidget#navRail::item:selected {{
        background: {colors.selected};
        border-left: 3px solid {colors.primary};
        color: {colors.text};
        font-weight: 600;
    }}

    QListWidget#settingsSectionList {{
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 12px;
        padding: 6px;
        outline: 0;
    }}
    QListWidget#settingsSectionList:hover {{
        background: {colors.surface};
        border-color: {colors.border};
    }}
    QListWidget#settingsSectionList::item {{
        padding: 8px 10px;
        margin: 2px 0;
        border-radius: 7px;
        border-left: 3px solid transparent;
        color: {colors.muted};
        font-weight: 500;
    }}
    QListWidget#settingsSectionList::item:hover {{
        background: {colors.hover};
        color: {colors.text};
    }}
    QListWidget#settingsSectionList::item:selected {{
        background: {colors.selected};
        border-left: 3px solid {colors.primary};
        color: {colors.text};
        font-weight: 600;
    }}

    /* ---- Elevated cards ---- */
    QGroupBox {{
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 14px;
        margin-top: 0px;
        padding: 34px 14px 10px 14px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: padding;
        subcontrol-position: top left;
        left: 14px;
        top: 12px;
        padding: 0;
        color: {colors.text};
        background: transparent;
        font-size: 10.5pt;
        font-weight: 700;
    }}
    QGroupBox#statCard, QGroupBox#keyCard {{
        background: {colors.surface_alt};
        border: 1px solid {subtle_border};
        border-radius: 10px;
        margin-top: 0px;
        padding: 10px 12px;
    }}
    QGroupBox#nestedCard {{
        background: {colors.surface_alt};
        border: 1px solid {subtle_border};
        border-radius: 10px;
        margin-top: 4px;
        padding: 32px 12px 12px 12px;
    }}

    QTabWidget#settingsTabs::pane {{ background: transparent; border: 0; }}
    QTabWidget#panelTabs::pane {{ background: transparent; border: 0; }}
    QFrame#selectionPopup {{
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 12px;
    }}
    QWidget#sharedAiNote {{
        background: {colors.surface_alt};
        border: 1px solid {subtle_border};
        border-radius: 10px;
    }}
    QFrame#settingsDrawer {{
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 14px;
    }}
    QFrame#settingsDrawer QGroupBox {{
        padding: 20px 10px 10px 10px;
    }}
    QDialog#toolSettingsDialog {{
        background: {colors.window};
        border: 1px solid {colors.border};
        border-radius: 14px;
    }}
    QFrame#toolSettingsHeader {{
        background: {colors.surface};
        border: 0;
        border-bottom: 1px solid {colors.border};
    }}
    QFrame#toolSettingsFooter {{
        background: {colors.surface};
        border: 0;
        border-top: 1px solid {colors.border};
    }}
    QScrollArea#toolSettingsScroll {{
        background: transparent;
        border: 0;
    }}
    QScrollArea#toolSettingsScroll > QWidget > QWidget {{
        background: transparent;
    }}
    QLabel#drawerTitle {{
        font-size: 11.5pt;
        font-weight: 700;
        color: {colors.text};
    }}
    QPushButton#drawerCloseButton {{
        background: {colors.surface_alt};
        border: 1px solid {colors.border};
        border-radius: 7px;
        padding: 0;
        color: {colors.text};
        font-size: 13pt;
        font-weight: 700;
    }}
    QPushButton#drawerCloseButton:hover {{
        background: {colors.hover};
        border-color: {colors.violet};
    }}
    QFrame#activityBar {{
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 10px;
    }}
    QFrame#activityBar[failed="true"] {{
        border-color: {danger_border};
    }}
    QLabel#activityTitle {{
        font-size: 9.5pt;
        font-weight: 600;
        color: {colors.text};
    }}
    QLabel#activityMeta {{
        font-size: 8.5pt;
        color: {colors.muted};
    }}
    QProgressBar#activityProgress {{
        border: 0;
        border-radius: 4px;
        background: {colors.surface_alt};
        min-height: 7px;
        max-height: 7px;
    }}
    QProgressBar#activityProgress::chunk {{
        background: {colors.primary};
        border-radius: 4px;
    }}
    QPushButton#activityStopButton {{
        min-height: 22px;
        padding: 3px 10px;
        font-size: 9pt;
    }}
    QTabWidget#settingsTabs QTabBar::tab {{
        background: transparent;
        border: 0;
        border-radius: 8px;
        padding: 8px 14px;
        margin: 0 6px 8px 0;
        color: {colors.muted};
        font-weight: 500;
    }}
    QTabWidget#settingsTabs QTabBar::tab:hover {{
        background: {colors.hover};
        color: {colors.text};
    }}
    QTabWidget#settingsTabs QTabBar::tab:selected {{
        background: {colors.selected};
        color: {colors.text};
        font-weight: 600;
    }}
    QTabWidget#panelTabs QTabBar::tab {{
        padding: 6px 12px;
        margin: 0 4px 6px 0;
        font-weight: 600;
    }}

    /* ---- Inputs & lists ---- */
    QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {{
        background: {colors.surface_alt};
        border: 1px solid {colors.border};
        border-radius: 8px;
        padding: 6px 10px;
        selection-background-color: {colors.primary};
        selection-color: #FFFFFF;
    }}
    QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover,
    QSpinBox:hover, QDoubleSpinBox:hover, QListWidget:hover {{
        background: {input_hover_bg};
        border-color: {colors.violet};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
    QSpinBox:focus, QDoubleSpinBox:focus {{
        background: {colors.surface_alt};
        border: 2px solid {colors.violet};
        padding: 5px 9px;
    }}
    QLineEdit, QComboBox {{ min-height: 24px; }}
    QSpinBox, QDoubleSpinBox {{ min-height: 21px; }}
    QComboBox::drop-down {{ border: 0; width: 26px; }}
    QComboBox::down-arrow {{
        image: url("{brand_asset('chevron-down.svg').as_posix()}");
        width: 15px;
        height: 15px;
    }}
    QComboBox QAbstractItemView {{
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 10px;
        outline: 0;
        /* No padding here on purpose. The popup is sized from the view's own
           height before the stylesheet is applied, so padding inside the view
           makes it taller than the place Qt chose for it — and the difference
           is pushed past the screen edge instead of being scrolled. The rows
           below already carry the breathing room. */
        /* Screen bounds are handled by FitsOnScreenCombo. Qt stylesheets do
           not support viewport units; a vh ceiling collapses this view. */
        selection-background-color: {colors.selected};
        selection-color: {colors.text};
    }}
    QComboBox QAbstractItemView::item {{
        padding: 6px 10px;
        margin: 2px 0;
        border-radius: 6px;
    }}
    QComboBox QAbstractItemView::item:selected {{
        background: {colors.selected};
        color: {colors.text};
    }}
    QComboBox QAbstractItemView::item:hover {{
        background: {colors.hover};
        color: {colors.text};
    }}
    QSpinBox::up-button, QSpinBox::down-button,
    QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
        background: transparent;
        border: 0;
        width: 22px;
    }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover,
    QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
        background: {colors.hover};
        border-radius: 4px;
    }}
    QListWidget {{ padding: 4px; outline: 0; }}
    QListWidget::item {{
        padding: 7px 10px;
        margin: 2px 0;
        border-radius: 7px;
    }}
    QListWidget::item:selected {{
        background: {colors.selected};
        color: {colors.text};
    }}
    QListWidget::item:hover {{
        background: {colors.hover};
    }}

    /* ---- Buttons (clear single-primary hierarchy) ---- */
    QPushButton {{
        min-height: 24px;
        background: {colors.surface_alt};
        border: 1px solid {colors.border};
        border-radius: 8px;
        padding: 6px 13px;
        font-weight: 600;
        color: {colors.text};
    }}
    QPushButton:hover {{
        background: {colors.hover};
        border-color: {colors.violet};
    }}
    QPushButton:pressed {{
        background: {colors.selected};
        border-color: {colors.primary};
    }}
    QPushButton#primaryButton {{
        min-height: 28px;
        color: #FFFFFF;
        background: {colors.primary};
        border: 1px solid {colors.primary};
        border-radius: 9px;
        padding: 6px 18px;
        font-weight: 700;
    }}
    QPushButton#primaryButton:hover {{
        background: {colors.primary_hover};
        border-color: {colors.primary_hover};
    }}
    QPushButton#primaryButton:pressed {{
        background: {colors.primary_pressed};
        border-color: {colors.primary_pressed};
    }}
    QPushButton#saveButton {{
        min-height: 26px;
        color: {colors.text};
        background: {save_bg};
        border: 1px solid {save_border};
        border-radius: 9px;
        padding: 6px 20px;
        font-weight: 700;
    }}
    QPushButton#saveButton:hover {{
        color: #FFFFFF;
        background: {save_hover_bg};
        border-color: {save_hover_bg};
    }}
    QPushButton#saveButton:pressed {{
        color: #FFFFFF;
        background: {colors.primary_pressed};
        border-color: {colors.primary_pressed};
    }}
    QPushButton#headerButton {{
        min-height: 22px;
        background: {colors.surface};
        border: 1px solid {colors.border};
        border-radius: 8px;
        padding: 5px 12px;
        font-weight: 600;
        color: {colors.text};
    }}
    QPushButton#headerButton:hover {{
        background: {colors.hover};
        border-color: {colors.violet};
    }}
    QPushButton#pageSettingsButton {{
        min-height: 22px;
        background: transparent;
        border: 1px solid {colors.border};
        border-radius: 8px;
        padding: 5px 12px;
        font-weight: 600;
        color: {colors.muted};
    }}
    QPushButton#pageSettingsButton:hover {{
        background: {colors.hover};
        border-color: {colors.violet};
        color: {colors.text};
    }}
    QPushButton#pageSettingsButton:checked {{
        background: {colors.selected};
        border-color: {colors.primary};
        color: {colors.text};
    }}
    QPushButton#modePill {{
        min-height: 26px;
        background: {colors.surface_alt};
        border: 1px solid {colors.border};
        border-radius: 9px;
        padding: 5px 12px;
        font-weight: 600;
        color: {colors.muted};
    }}
    QPushButton#modePill:hover {{
        background: {colors.hover};
        border-color: {colors.violet};
        color: {colors.text};
    }}
    QPushButton#modePill:checked {{
        background: {colors.selected};
        border: 1.5px solid {colors.primary};
        color: {colors.text};
    }}
    QPushButton#accentButton {{
        background: transparent;
        border: 1px solid {colors.violet};
        color: {colors.text};
    }}
    QPushButton#accentButton:hover {{
        background: {colors.primary};
        border-color: {colors.primary};
        color: #FFFFFF;
    }}
    QPushButton#dangerButton {{
        background: transparent;
        border: 1px solid {danger_border};
        color: {colors.danger};
    }}
    QPushButton#dangerButton:hover {{
        background: {colors.danger_fill};
        border-color: {colors.danger_fill};
        color: #FFFFFF;
    }}
    QPushButton:focus, QPushButton#accentButton:focus,
    QPushButton#dangerButton:focus, QPushButton#headerButton:focus,
    QPushButton#pageSettingsButton:focus {{
        border: 2px solid {colors.violet};
        padding: 5px 12px;
    }}
    QPushButton#primaryButton:focus {{
        border: 2px solid {colors.violet};
        padding: 5px 17px;
    }}
    QPushButton#saveButton:focus {{
        border: 2px solid {colors.violet};
        padding: 5px 19px;
    }}
    QPushButton:disabled, QPushButton#primaryButton:disabled,
    QPushButton#saveButton:disabled, QPushButton#accentButton:disabled,
    QPushButton#dangerButton:disabled {{
        color: {colors.muted};
        background: {colors.window};
        border-color: {colors.border};
    }}

    /* ---- Checkboxes (rounded A-style toggle switches) ---- */
    QCheckBox {{
        spacing: 10px;
        padding: 3px 2px;
        color: {colors.text};
    }}
    QCheckBox:disabled {{
        color: {colors.muted};
    }}
    QCheckBox:focus {{
        outline: 1px solid {colors.violet};
    }}
    QCheckBox::indicator {{
        width: 38px;
        height: 20px;
        border: 0;
        background: transparent;
    }}
    QCheckBox::indicator:unchecked {{
        image: url("{brand_asset(f'switch-{colors.mode}-off.svg').as_posix()}");
    }}
    QCheckBox::indicator:unchecked:hover {{
        image: url("{brand_asset(f'switch-{colors.mode}-off-hover.svg').as_posix()}");
    }}
    QCheckBox::indicator:unchecked:focus {{
        image: url("{brand_asset(f'switch-{colors.mode}-off-focus.svg').as_posix()}");
    }}
    QCheckBox::indicator:unchecked:disabled {{
        image: url("{brand_asset(f'switch-{colors.mode}-off-disabled.svg').as_posix()}");
    }}
    QCheckBox::indicator:checked {{
        image: url("{brand_asset(f'switch-{colors.mode}-on.svg').as_posix()}");
    }}
    QCheckBox::indicator:checked:hover {{
        image: url("{brand_asset(f'switch-{colors.mode}-on-hover.svg').as_posix()}");
    }}
    QCheckBox::indicator:checked:focus {{
        image: url("{brand_asset(f'switch-{colors.mode}-on-focus.svg').as_posix()}");
    }}
    QCheckBox::indicator:checked:disabled {{
        image: url("{brand_asset(f'switch-{colors.mode}-on-disabled.svg').as_posix()}");
    }}

    /* ---- Slim scrollbars ---- */
    QScrollBar:vertical {{
        background: transparent;
        width: 12px;
        margin: 2px 1px 2px 1px;
    }}
    QScrollBar::handle:vertical {{
        background: {colors.border};
        border-radius: 4px;
        min-height: 36px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {colors.violet}; }}
    QScrollBar::handle:vertical:pressed {{ background: {colors.primary}; }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 12px;
        margin: 1px 2px 1px 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {colors.border};
        border-radius: 4px;
        min-width: 36px;
    }}
    QScrollBar::handle:horizontal:hover {{ background: {colors.violet}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{
        background: none;
        border: 0;
        width: 0;
        height: 0;
    }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* ---- Menus, tooltips, tabs & feedback ---- */
    QToolTip {{
        background: {colors.surface};
        color: {colors.text};
        border: 1px solid {colors.border};
        border-radius: 7px;
        padding: 6px 9px;
    }}
    QMenu {{
        background: {colors.surface};
        color: {colors.text};
        border: 1px solid {colors.border};
        border-radius: 10px;
        padding: 6px;
    }}
    QMenu::item {{
        background: transparent;
        color: {colors.text};
        border-radius: 6px;
        padding: 7px 26px 7px 10px;
    }}
    QMenu::item:selected {{
        background: {colors.selected};
        color: {colors.text};
    }}
    QMenu::item:disabled {{ color: {colors.muted}; }}
    QMenu::separator {{
        background: {colors.border};
        height: 1px;
        margin: 5px 8px;
    }}
    QTabWidget::pane {{ border: 0; background: transparent; top: -1px; }}
    QTabBar {{ qproperty-drawBase: 0; }}
    QTabBar::tab {{
        background: transparent;
        color: {colors.muted};
        border: 0;
        border-bottom: 2px solid transparent;
        padding: 8px 14px;
        margin-right: 4px;
        font-weight: 600;
    }}
    QTabBar::tab:hover {{
        color: {colors.text};
        background: {colors.hover};
        border-top-left-radius: 7px;
        border-top-right-radius: 7px;
    }}
    QTabBar::tab:selected {{
        color: {colors.text};
        border-bottom-color: {colors.primary};
    }}
    QPushButton#disclosure {{ text-align: left; background: transparent; }}
    QPushButton#disclosure:checked {{ background: {colors.selected}; }}
    QListWidget#sectionMenu {{ background: transparent; border: 0; }}
    QProgressBar {{
        border: 1px solid {colors.border};
        border-radius: 7px;
        background: {colors.surface_alt};
        min-height: 16px;
        text-align: center;
        font-size: 9pt;
        font-weight: 600;
    }}
    QProgressBar::chunk {{
        background: {colors.primary};
        border-radius: 6px;
    }}
    QMessageBox {{ background: {colors.surface}; }}
    QFrame#saveBanner {{
        background: {_mix(colors.surface, colors.success, 0.12)};
        border: 1px solid {_mix(colors.surface, colors.success, 0.48)};
        border-radius: 10px;
    }}
    QLabel#saveBannerMark {{
        color: {colors.success};
        background: {_mix(colors.surface, colors.success, 0.20)};
        border: 1px solid {_mix(colors.surface, colors.success, 0.45)};
        border-radius: 13px;
        font-size: 11pt;
        font-weight: 700;
    }}
    QLabel#saveBannerText {{ color: {colors.text}; font-weight: 600; }}
    QLabel#shortcutGroup {{
        color: {colors.violet};
        font-size: 8.5pt;
        font-weight: 700;
        letter-spacing: 0.5px;
        padding-top: 10px;
    }}
    QFrame#shortcutRow {{
        background: transparent;
        border: 0;
        border-bottom: 1px solid {subtle_border};
    }}
    QFrame#shortcutRow[last="true"] {{ border-bottom: 0; }}
    QLabel#shortcutIcon {{
        background: {colors.chip_bg};
        border: 0;
        border-radius: 8px;
    }}
    QLabel#shortcutName {{ font-weight: 600; color: {colors.text}; }}
    QPushButton#shortcutClear {{
        background: {colors.surface_alt};
        border: 1px solid {colors.border};
        border-radius: 7px;
        padding: 0;
        min-width: 30px;
        max-width: 30px;
        min-height: 30px;
        max-height: 30px;
        color: {colors.muted};
        font-size: 13pt;
        font-weight: 600;
    }}
    QPushButton#shortcutClear:hover {{
        background: {colors.hover};
        color: {colors.danger};
        border-color: {danger_border};
    }}
    QPushButton#linkButton {{
        background: transparent;
        border: 0;
        padding: 0 4px;
        color: {colors.violet};
        font-weight: 600;
    }}
    QPushButton#linkButton:hover {{ text-decoration: underline; }}
    QLabel#keyChip {{
        color: {colors.violet};
        background: {colors.chip_bg};
        border: 1px solid {_mix(colors.surface, colors.violet, 0.45)};
        border-radius: 9px;
        padding: 2px 10px;
        font-weight: 700;
    }}
    QFrame#keyEditorPanel {{
        background: {colors.surface_alt};
        border: 1px solid {_mix(colors.border, colors.violet, 0.45)};
        border-radius: 12px;
    }}
    QFrame#keyEditorPanel QLineEdit {{
        background: {colors.surface};
        min-height: 24px;
    }}
    QFrame#keyEditorPanel QPushButton {{
        background: {colors.surface};
    }}
    QFrame#keyEditorPanel QPushButton:hover {{
        background: {colors.hover};
        border-color: {colors.violet};
    }}
    QFrame#keyEditorPanel QPushButton#primaryButton {{
        background: {colors.primary};
        border-color: {colors.primary};
        color: #FFFFFF;
    }}
    QFrame#keyEditorPanel QPushButton#primaryButton:hover {{
        background: {colors.primary_hover};
        border-color: {colors.primary_hover};
    }}
    QLabel#keyEditorTitle {{
        font-size: 10.5pt;
        font-weight: 700;
        color: {colors.text};
    }}
    QFrame#keyEditorRule {{
        background: {subtle_border};
        border: 0;
        min-height: 1px;
        max-height: 1px;
    }}
    """


def qt_palette(colors: Palette) -> QPalette:
    result = QPalette()
    mapping = {
        QPalette.ColorRole.Window: colors.window,
        QPalette.ColorRole.WindowText: colors.text,
        QPalette.ColorRole.Base: colors.surface,
        QPalette.ColorRole.AlternateBase: colors.surface_alt,
        QPalette.ColorRole.ToolTipBase: colors.surface,
        QPalette.ColorRole.ToolTipText: colors.text,
        QPalette.ColorRole.Text: colors.text,
        QPalette.ColorRole.Button: colors.surface_alt,
        QPalette.ColorRole.ButtonText: colors.text,
        QPalette.ColorRole.BrightText: colors.danger,
        QPalette.ColorRole.Highlight: colors.primary,
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.PlaceholderText: colors.muted,
    }
    for role, value in mapping.items():
        result.setColor(role, QColor(value))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.ButtonText):
        result.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors.muted))
    return result


class ThemeManager:
    selected_mode = ThemeMode.DARK
    resolved_mode = ThemeMode.DARK
    _app = None
    _applied_app = None
    _applied_mode = None

    @classmethod
    def apply(cls, mode, app=None):
        cls.selected_mode = normalize(mode)
        cls.resolved_mode = resolve(cls.selected_mode)
        cls._app = app or cls._app
        colors = palette(cls.resolved_mode)
        if cls._app is not None:
            # A save re-applies the unchanged mode: rebuilding a ~14KB
            # stylesheet and repolishing every widget then costs ~38ms with
            # the window open. Only the first apply per (mode, app) pays it.
            if cls._applied_app is not cls._app or cls._applied_mode != cls.resolved_mode.value:
                cls._app.setStyle("Fusion")
                cls._app.setProperty("wordarcBaseStyle", "Fusion")
                cls._app.setPalette(qt_palette(colors))
                cls._app.setStyleSheet(stylesheet(colors))
                cls._app.setProperty("wordarcTheme", cls.resolved_mode.value)
                cls._applied_app = cls._app
                cls._applied_mode = cls.resolved_mode.value
        try:
            import overlay
            overlay.set_theme(colors)
            import trayicon
            trayicon.set_theme(colors)
        except ImportError:
            pass
        try:
            import selection_bar
            selection_bar.set_theme(colors)
        except (ImportError, AttributeError):
            pass
        return cls.resolved_mode