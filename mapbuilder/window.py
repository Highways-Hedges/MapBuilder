"""The Map Builder window. Two pages: the library (library_view.py), and the editor for one map:
layers and language on the left, the map in the middle, the names on the right.

Everything typed is saved at once, to the project's project.json and to names.json.
"""
import math
import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QScrollArea,
                               QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import project as proj
from . import tags
from .library_view import LibraryView
from .render import Map

MISSING, UNCHECKED = QColor('#f6c7c1'), QColor('#f8e3a8')
PICTURES = 'Pictures (*.png *.jpg *.jpeg *.webp *.tif *.tiff)'
COL_TAG, COL_ENGLISH, COL_OTHER, COL_REMOVE = range(4)


class Preview(QLabel):
    """The drawn map. A click picks the tag under the pointer."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

    def mousePressEvent(self, event):
        zoom = self.window.zoom
        self.window.pick_at(event.position().x() / zoom, event.position().y() / zoom)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.window.set_zoom(self.window.zoom * (1.25 if event.angleDelta().y() > 0 else 0.8))
        else:
            super().wheelEvent(event)


class Window(QMainWindow):
    def __init__(self, folder=None):
        super().__init__()
        self.setWindowTitle('Map Builder')
        self.resize(1400, 850)
        self.folder = self.project = self.map = None
        self.names = proj.load_names()
        self.zoom, self.image, self.rows = 0.5, None, []

        self.layers = QListWidget()
        self.layers.itemChanged.connect(self.layers_changed)
        self.language = QComboBox()
        for code, (name, _) in proj.LANGS.items():
            self.language.addItem(name, code)
        self.language.currentIndexChanged.connect(self.language_changed)
        self.scale = QSpinBox(minimum=1, maximum=4, value=1, suffix=' x size')
        export_one, export_all = QPushButton('Export this language'), QPushButton('Export all languages')
        export_one.clicked.connect(lambda: self.export([self.lang()]))
        export_all.clicked.connect(lambda: self.export(list(proj.LANGS)))
        side = QVBoxLayout()
        for widget in (QLabel('Layers to draw'), self.layers, QLabel('Language'), self.language,
                       QLabel('Exported picture'), self.scale, export_one, export_all):
            side.addWidget(widget)
        left = QWidget()
        left.setLayout(side)
        left.setMaximumWidth(230)

        self.preview = Preview(self)
        scroll = QScrollArea()
        scroll.setWidget(self.preview)
        scroll.setWidgetResizable(True)
        self.scroll = scroll

        self.table = QTableWidget(0, 4)
        self.table.setIconSize(QSize(150, 34))
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(COL_ENGLISH, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(COL_OTHER, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(COL_TAG, 160)
        self.table.setColumnWidth(COL_REMOVE, 70)
        self.table.itemChanged.connect(self.cell_changed)
        self.table.currentCellChanged.connect(lambda *_: self.show_map())

        split = QSplitter()
        for widget in (left, scroll, self.table):
            split.addWidget(widget)
        split.setSizes([220, 720, 460])
        self.library = LibraryView(self)
        self.pages = QTabWidget()
        self.pages.addTab(self.library, 'Library')
        self.pages.addTab(split, 'Editor')
        self.pages.currentChanged.connect(lambda page: page == 0 and self.library.refresh())
        self.setCentralWidget(self.pages)

        menu = self.menuBar().addMenu('&Map')
        for text, slot, key in (('&New map from pictures…', self.new_project, 'Ctrl+N'),
                                ('&Open map folder…', self.open_dialog, 'Ctrl+O'),
                                ('&Find tags again', self.find_again, None)):
            action = QAction(text, self)
            action.triggered.connect(slot)
            if key:
                action.setShortcut(key)
            menu.addAction(action)
        view = self.menuBar().addMenu('&View')
        for text, factor, key in (('Zoom &in', 1.25, 'Ctrl+='), ('Zoom &out', 0.8, 'Ctrl+-')):
            action = QAction(text, self)
            action.setShortcut(key)
            action.triggered.connect(lambda _=False, f=factor: self.set_zoom(self.zoom * f))
            view.addAction(action)
        self.statusBar().showMessage('Double-click a map to open it, or make a new map from pictures (Map menu).')
        if folder and (Path(folder) / 'project.json').exists():
            self.open(folder)

    # ---- opening ----

    def open_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, 'Open map folder', str(proj.LIBRARY))
        if not folder:
            return
        if not (Path(folder) / 'project.json').exists():
            QMessageBox.warning(self, 'Map Builder', 'That folder has no project.json, so it is not a map folder.')
            return
        self.open(folder)

    def new_project(self):
        base, _ = QFileDialog.getOpenFileName(self, 'Base picture (the map without names)', '', PICTURES)
        if not base:
            return
        layers, _ = QFileDialog.getOpenFileNames(self, 'Layer pictures (transparent, with the name tags)',
                                                 str(Path(base).parent), PICTURES)
        if not layers:
            return
        name, ok = QInputDialog.getText(self, 'New map', 'Name of the map (used for its folder and files):')
        name = '_'.join(name.split()).lower()
        if not ok or not name:
            return
        folder = proj.LIBRARY / name
        if folder.exists():
            QMessageBox.warning(self, 'Map Builder', f'There is already a map named {name}.')
            return
        self.busy(lambda: proj.create(folder, base, sorted(layers)))
        self.open(folder)

    def find_again(self):
        if self.project:
            self.busy(lambda: proj.save(self.folder, proj.detect(self.folder, self.project)))
            self.open(self.folder)

    def busy(self, work):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return work()
        finally:
            QApplication.restoreOverrideCursor()

    def open(self, folder):
        self.folder = Path(folder).resolve()
        self.project = proj.load(folder)
        self.setWindowTitle(f'Map Builder: {self.folder.name}')
        self.pages.blockSignals(True)
        self.pages.setCurrentIndex(1)
        self.pages.blockSignals(False)
        self.layers.blockSignals(True)
        self.layers.clear()
        for name in self.project['layers']:
            item = QListWidgetItem(name)
            item.setCheckState(Qt.CheckState.Checked)
            self.layers.addItem(item)
        self.layers.blockSignals(False)
        self.pictures = [Image.open(self.folder / name).convert('RGBA') for name in self.project['layers']]
        self.rebuild()

    def rebuild(self):
        """After a tag is added, removed or restored: prepares the layers again."""
        self.map = self.busy(lambda: Map(self.folder, self.shown(), self.project, self.names))
        self.fill_table()
        self.show_map()

    # ---- the table of names ----

    def lang(self):
        return self.language.currentData()

    def shown(self):
        return [i for i in range(self.layers.count()) if self.layers.item(i).checkState() == Qt.CheckState.Checked]

    def fill_table(self):
        lang = self.lang()
        self.rows = [n for n, label in enumerate(self.project['labels']) if label['layer'] in self.map.shown]
        self.table.blockSignals(True)
        self.table.setHorizontalHeaderLabels(['Tag', 'English name', proj.LANGS[lang][0], 'Remove'])
        self.table.setColumnHidden(COL_OTHER, lang == 'en')
        self.table.setRowCount(len(self.rows))
        for row, n in enumerate(self.rows):
            label = self.project['labels'][n]
            tag = QTableWidgetItem()
            tag.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            if label.get('plain'):
                tag.setText('(added text)')
            else:
                crop = tags.upright(self.pictures[label['layer']], label['box'], label['angle'], pad=2)
                crop.thumbnail((300, 68))
                image = QImage(crop.tobytes(), crop.width, crop.height, 4 * crop.width, QImage.Format.Format_RGBA8888)
                tag.setIcon(QIcon(QPixmap.fromImage(image.copy())))
            self.table.setItem(row, COL_TAG, tag)
            self.table.setItem(row, COL_ENGLISH, QTableWidgetItem(label.get('text', '').replace('\n', ' / ')))
            other = QTableWidgetItem()
            if label.get('translate') is False:
                other.setText('(same in every language)')
                other.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, COL_OTHER, other)
            remove = QTableWidgetItem()
            if label.get('plain'):
                remove.setFlags(Qt.ItemFlag.ItemIsEnabled)
            else:
                remove.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                remove.setCheckState(Qt.CheckState.Checked if label.get('drop') else Qt.CheckState.Unchecked)
                remove.setToolTip('Ticked: the tag is taken off the map and nothing is drawn in its place.')
            self.table.setItem(row, COL_REMOVE, remove)
            self.table.setRowHeight(row, 38)
            self.fill_other(row)
        self.table.blockSignals(False)
        self.count()

    def fill_other(self, row):
        """Shows a row's translation, red if there is none, yellow if nobody has checked it."""
        label, lang = self.project['labels'][self.rows[row]], self.lang()
        item = self.table.item(row, COL_OTHER)
        if label.get('translate') is False or lang == 'en':
            return
        entry = self.names.get(proj.key(label.get('text', '')), {})
        item.setText(entry.get(lang, '').replace('\n', ' / '))
        blank = not label.get('text') or label.get('drop')
        colour = None if blank else MISSING if not entry.get(lang) else UNCHECKED if entry.get('_check') else None
        item.setBackground(QBrush(colour) if colour else QBrush())
        item.setToolTip('' if not colour else 'No translation yet: the map shows the English name.'
                        if colour is MISSING else 'Not yet checked by a reader of the language. Edit it to mark it checked.')

    def count(self):
        if not self.map:
            return
        lang, labels = self.lang(), [self.project['labels'][n] for n in self.rows]
        unnamed = sum(1 for label in labels if not label.get('text') and not label.get('drop'))
        missing = len(self.map.missing(lang))
        unchecked = len({proj.key(l['text']) for l in labels if l.get('text') and not l.get('drop')
                         and l.get('translate') is not False and lang != 'en'
                         and self.names.get(proj.key(l['text']), {}).get('_check')})
        self.statusBar().showMessage(f'{len(labels)} tags.  Without an English name: {unnamed}.  '
                                     f'Without a {proj.LANGS[lang][0]} name: {missing}.  Not checked: {unchecked}.  '
                                     'Use " / " for a new line.  Ctrl + wheel zooms.')

    def cell_changed(self, item):
        row, label = item.row(), self.project['labels'][self.rows[item.row()]]
        text = '\n'.join(part.strip() for part in item.text().split('/')) if ' / ' in item.text() else item.text().strip()
        if item.column() == COL_ENGLISH:
            label['text'] = text
            proj.save(self.folder, self.project)
            self.table.blockSignals(True)
            self.fill_other(row)
            self.table.blockSignals(False)
        elif item.column() == COL_OTHER:
            if not label.get('text'):
                return
            entry = self.names.setdefault(proj.key(label['text']), {})
            if text:
                entry[self.lang()] = text
            else:
                entry.pop(self.lang(), None)
            entry.pop('_check', None)
            proj.save_names(self.names)
            self.table.blockSignals(True)
            for other_row in range(len(self.rows)):          # the same name may be on several tags
                self.fill_other(other_row)
            self.table.blockSignals(False)
        elif item.column() == COL_REMOVE:
            if item.checkState() == Qt.CheckState.Checked:
                label['drop'] = True
            else:
                label.pop('drop', None)
            proj.save(self.folder, self.project)
            current = self.table.currentRow()
            self.rebuild()
            self.table.setCurrentCell(current, COL_ENGLISH)
            return
        self.count()
        self.show_map()

    # ---- the map ----

    def layers_changed(self):
        if self.map:
            self.map.shown = set(self.shown())
            self.fill_table()
            self.show_map()

    def language_changed(self):
        if self.map:
            self.fill_table()
            self.show_map()

    def set_zoom(self, zoom):
        self.zoom = min(4, max(0.1, zoom))
        self.show_map(redraw=False)

    def show_map(self, redraw=True):
        if not self.map:
            return
        if redraw or self.image is None:
            self.image = self.map.draw(self.lang())
        picture = QPixmap.fromImage(self.image).scaled(
            self.image.size() * self.zoom, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        row = self.table.currentRow()
        if 0 <= row < len(self.rows):                       # mark where the chosen tag was in the original
            cx, cy, w, h = self.project['labels'][self.rows[row]]['box']
            painter = QPainter(picture)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor('#e6007e'), 2))
            painter.translate(cx * self.zoom, cy * self.zoom)
            painter.rotate(self.project['labels'][self.rows[row]].get('angle', 0))
            painter.drawRect(round(-w * self.zoom / 2) - 3, round(-h * self.zoom / 2) - 3,
                             round(w * self.zoom) + 6, round(h * self.zoom) + 6)
            painter.end()
        self.preview.setPixmap(picture)

    def pick_at(self, x, y):
        """Chooses the topmost tag whose original place holds the point."""
        for row in reversed(range(len(self.rows))):
            label = self.project['labels'][self.rows[row]]
            cx, cy, w, h = label['box']
            angle = math.radians(label.get('angle', 0))
            u = (x - cx) * math.cos(angle) + (y - cy) * math.sin(angle)
            v = -(x - cx) * math.sin(angle) + (y - cy) * math.cos(angle)
            if abs(u) <= w / 2 and abs(v) <= h / 2:
                self.table.setCurrentCell(row, COL_ENGLISH)
                self.table.scrollToItem(self.table.item(row, COL_ENGLISH))
                return

    def export(self, langs):
        if not self.map:
            return
        done = self.busy(lambda: self.map.save(self.folder / 'out', langs, self.scale.value()))
        untranslated = sum(1 for _, missing in done if missing)
        QMessageBox.information(self, 'Map Builder', f'{len(done)} picture(s) written to\n{self.folder / "out"}'
                                + (f'\n\n{untranslated} of them still show some names in English.' if untranslated else ''))


def run(folder=None):
    app = QApplication(sys.argv[:1])
    window = Window(folder)
    window.show()
    return app.exec()
