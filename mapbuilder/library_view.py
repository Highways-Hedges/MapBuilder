"""The library page of the window: the maps made here, and the list of scanned atlas maps.

Catalogue details (title, region, period, keywords) are typed into the tables or filled in by Claude.
"""
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QInputDialog, QLineEdit, QMessageBox, QProgressDialog, QPushButton, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from . import catalogue, library
from . import project as proj
from . import remake

DETAIL_COLUMNS = {3: 'title', 4: 'region', 5: 'period', 6: 'keywords'}
ID = Qt.ItemDataRole.UserRole
TURNS = {'The scans are the right way up': 0, 'Turn clockwise first (the title reads upwards)': -90,
         'Turn anticlockwise first (the title reads downwards)': 90, 'Turn upside down first': 180}


def _table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setIconSize(QSize(96, 60))
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setColumnWidth(0, 104)
    table.setColumnWidth(1, 230)
    table.setColumnWidth(2, 190)
    table.setColumnWidth(7, 150)
    table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
    table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
    table.setSortingEnabled(True)
    return table


def _fixed(text):
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    return item


def _shown(key, value):
    return ', '.join(value) if key == 'keywords' else value


def _typed(key, text):
    return [word.strip() for word in text.split(',') if word.strip()] if key == 'keywords' else text.strip()


class LibraryView(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.scans = library.load_scans()
        self.search = QLineEdit(placeholderText='Search title, region, period, keywords, atlas…')
        self.search.textChanged.connect(self.filter)
        self.todo = QCheckBox('Only scans not remade yet')
        self.todo.toggled.connect(self.filter)
        buttons = QHBoxLayout()
        buttons.addWidget(self.search, 1)
        buttons.addWidget(self.todo)
        for text, slot, tip in (
                ('Open', self.open_selected, 'A map opens in the editor; a scan opens in your picture viewer.'),
                ('Find details with AI', self.identify, 'Sends the selected pictures to Claude and fills in the '
                                                        'details that are still empty.'),
                ('Remake with AI…', self.remake, 'Sends the selected scans to Gemini, which draws each again as a base '
                                                 'and a layer of name tags, and adds them to the library.'),
                ('Remade as…', self.link, 'Records which library map was made from the selected scans.'),
                ('List scans in folder…', self.choose_scans, 'Lists the pictures of a folder of scanned atlases.')):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        self.maps_table = _table(['Picture', 'Map', 'Tags', 'Title', 'Region', 'Period', 'Keywords', 'Made from'])
        self.scans_table = _table(['Picture', 'Atlas', 'Scan', 'Title', 'Region', 'Period', 'Keywords', 'Remade as'])
        for table in (self.maps_table, self.scans_table):
            table.itemChanged.connect(self.cell_changed)
            table.cellDoubleClicked.connect(lambda row, column: column < 3 and self.open_selected())
        self.tabs = QTabWidget()
        self.tabs.addTab(self.maps_table, 'Maps')
        self.tabs.addTab(self.scans_table, 'Scanned maps')
        self.tabs.currentChanged.connect(self.filter)
        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.tabs)
        self.refresh()

    # ---- filling ----

    def refresh(self):
        self.fill_maps()
        self.fill_scans()
        self.filter()

    def _fill(self, table, rows):
        """rows: [(id, picture file, [text of columns 1-2], details dict, text of column 7)]."""
        table.blockSignals(True)
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for row, (key, picture, fixed, details, last) in enumerate(rows):
            first = QTableWidgetItem()
            first.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            first.setData(ID, key)
            if picture and Path(picture).exists():
                first.setIcon(QIcon(str(library.thumb(picture))))
            table.setItem(row, 0, first)
            for column, text in enumerate(fixed, 1):
                table.setItem(row, column, _fixed(text))
            for column, name in DETAIL_COLUMNS.items():
                table.setItem(row, column, QTableWidgetItem(_shown(name, details.get(name, [] if name == 'keywords' else ''))))
            table.setItem(row, 7, _fixed(last))
            table.setRowHeight(row, 64)
            if row % 20 == 0:
                QApplication.processEvents()        # the first showing makes the small pictures, which takes a while
        table.setSortingEnabled(True)
        table.blockSignals(False)

    def fill_maps(self):
        rows = []
        for name, folder in library.maps():
            project = proj.load(folder)
            made_from = ', '.join(scan['id'] for scan in self.scans['scans'] if scan['remade'] == name)
            tags = sum(1 for label in project['labels'] if not label.get('drop') and not label.get('plain'))
            rows.append((name, folder / project['base'], [name, str(tags)], project.get('about', {}), made_from))
        self._fill(self.maps_table, rows)

    def fill_scans(self):
        root = library.scans_root(self.scans) if self.scans['root'] else None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._fill(self.scans_table, [(scan['id'], root / scan['file'], [self.scans['atlases'][scan['atlas']],
                                           Path(scan['file']).stem], scan, scan['remade'])
                                          for scan in self.scans['scans']])
        finally:
            QApplication.restoreOverrideCursor()
        done = sum(1 for scan in self.scans['scans'] if scan['remade'])
        self.tabs.setTabText(1, f'Scanned maps ({done} of {len(self.scans["scans"])} remade)')
        self.tabs.setTabText(0, f'Maps ({self.maps_table.rowCount()})')

    def filter(self):
        table, words = self.tabs.currentWidget(), self.search.text().casefold().split()
        for row in range(table.rowCount()):
            text = ' '.join(table.item(row, column).text() for column in range(1, 8)).casefold()
            hide = not all(word in text for word in words)
            if table is self.scans_table and self.todo.isChecked() and table.item(row, 7).text():
                hide = True
            table.setRowHidden(row, hide)

    # ---- records ----

    def on_scans(self):
        return self.tabs.currentWidget() is self.scans_table

    def selected(self):
        table = self.tabs.currentWidget()
        return [(row, table.item(row, 0).data(ID)) for row in sorted({i.row() for i in table.selectedIndexes()})
                if not table.isRowHidden(row)]

    def scan(self, scan_id):
        return next(scan for scan in self.scans['scans'] if scan['id'] == scan_id)

    def set_details(self, key, details):
        """Stores catalogue details of a scan (id) or a map (name)."""
        if self.on_scans():
            self.scan(key).update(details)
            library.save_scans(self.scans)
            return
        folder = proj.LIBRARY / key
        project = proj.load(folder)
        project['about'] = {**project.get('about', {}), **details}
        proj.save(folder, project)
        if self.window.folder == folder:              # the same map is open in the editor
            self.window.project['about'] = project['about']

    def details(self, key):
        return self.scan(key) if self.on_scans() else proj.load(proj.LIBRARY / key).get('about', {})

    def cell_changed(self, item):
        name = DETAIL_COLUMNS.get(item.column())
        if name:
            self.set_details(item.tableWidget().item(item.row(), 0).data(ID), {name: _typed(name, item.text())})

    # ---- buttons ----

    def open_selected(self):
        for _, key in self.selected()[:1]:
            if self.on_scans():
                file = library.scans_root(self.scans) / self.scan(key)['file']
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(file)))
            else:
                self.window.open(proj.LIBRARY / key)

    def choose_scans(self):
        folder = QFileDialog.getExistingDirectory(
            self, 'Folder of scanned atlases (one folder per atlas, each with a "maps" folder)',
            str(library.scans_root(self.scans)) if self.scans['root'] else '')
        if folder:
            self.scans = library.list_scans(folder)
            self.refresh()
            self.tabs.setCurrentWidget(self.scans_table)

    def link(self):
        chosen = self.selected()
        if not self.on_scans() or not chosen:
            QMessageBox.information(self, 'Map Builder', 'Select one or more rows under "Scanned maps" first.')
            return
        names = ['(not remade)'] + [name for name, _ in library.maps()]
        name, ok = QInputDialog.getItem(self, 'Remade as', f'Library map made from the {len(chosen)} selected scan(s):',
                                        names, 0, False)
        if ok:
            for _, key in chosen:
                self.scan(key)['remade'] = '' if name == names[0] else name
            library.save_scans(self.scans)
            self.refresh()

    def identify(self):
        chosen = self.selected()
        if not chosen:
            QMessageBox.information(self, 'Map Builder', 'Select the rows to find details for first.')
            return
        if QMessageBox.question(
                self, 'Find details with AI',
                f'Send {len(chosen)} picture(s) to Claude ({catalogue.MODEL})?\n\nEach picture is one request, about '
                'one US cent, billed to your Claude API account.\nOnly details that are still empty are filled in.'
        ) != QMessageBox.StandardButton.Yes:
            return
        table, filled = self.tabs.currentWidget(), 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for count, (row, key) in enumerate(chosen, 1):
                self.window.statusBar().showMessage(f'Asking Claude about picture {count} of {len(chosen)}…')
                QApplication.processEvents()
                if self.on_scans():
                    scan = self.scan(key)
                    image, source = Image.open(library.scans_root(self.scans) / scan['file']), self.scans['atlases'][scan['atlas']]
                else:
                    image, source = library.flat(proj.LIBRARY / key, proj.load(proj.LIBRARY / key)), ''
                found = catalogue.identify(image, source)
                now = self.details(key)
                new = {name: value for name, value in found.items() if name in library.DETAILS and not now.get(name)}
                self.set_details(key, new)
                table.blockSignals(True)
                for column, name in DETAIL_COLUMNS.items():
                    if name in new:
                        table.item(row, column).setText(_shown(name, new[name]))
                table.blockSignals(False)
                filled += 1
        except catalogue.CatalogueError as error:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, 'Find details with AI', f'{error}\n\n{filled} of {len(chosen)} picture(s) were done.')
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        finally:
            QApplication.restoreOverrideCursor()
        self.window.statusBar().showMessage(f'Details found for {filled} picture(s).')

    def remake(self):
        scans = [self.scan(key) for _, key in self.selected()] if self.on_scans() else []
        scans = [scan for scan in scans if not scan['remade']]
        if not scans:
            QMessageBox.information(self, 'Map Builder', 'Select one or more rows under "Scanned maps" that are not '
                                                         'remade yet.')
            return
        turn, ok = QInputDialog.getItem(
            self, 'Remake with AI',
            f'Send {len(scans)} scan(s) to Gemini ({remake.MODEL})?\n\nEach map is two pictures, {remake.COST} a map, '
            'billed to your Gemini API account.\nThe turn below is used for all the selected scans.', list(TURNS), 0, False)
        if not ok:
            return
        progress = QProgressDialog('', 'Stop after this map', 0, len(scans), self)
        progress.setWindowTitle('Remake with AI')
        progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        step, made, problem = [''], [], ''
        with ThreadPoolExecutor(1) as worker:       # a picture can take minutes; the window must stay alive
            for count, scan in enumerate(scans):
                if progress.wasCanceled():
                    break
                progress.setValue(count)
                job = worker.submit(remake.remake, scan, library.scans_root(self.scans) / scan['file'], TURNS[turn],
                                    lambda text: step.__setitem__(0, text))
                while not job.done():
                    progress.setLabelText(f'Map {count + 1} of {len(scans)}: {step[0]}…')
                    QApplication.processEvents()
                    wait([job], timeout=0.05)
                try:
                    scan['remade'] = job.result()
                except (remake.RemakeError, OSError) as error:      # OSError: a scan that cannot be read, a full disk
                    problem = str(error)
                    break
                library.save_scans(self.scans)
                made.append(scan['remade'])
        progress.close()
        progress.deleteLater()
        self.refresh()
        if problem:
            QMessageBox.warning(self, 'Remake with AI', f'{problem}\n\n{len(made)} of {len(scans)} map(s) were made.')
        self.window.statusBar().showMessage(f'{len(made)} map(s) made. Open each one to type the names on its tags.')
