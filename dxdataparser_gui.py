"""Qt Widgets front end for the DXDataParser conversion engine."""

import sys
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QPoint, QThread, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import QApplication, QFileDialog, QListWidgetItem, QMessageBox, QVBoxLayout, QWidget

from conversion_progress import ConversionCancelled
from dxdataparser import SUPPORTED, conversion_summary, convert_batch, main as cli_main


def load_form(filename: str, parent: QWidget) -> QWidget:
    path = Path(__file__).resolve().parent / "ui" / filename
    loader = QUiLoader()
    form = loader.load(str(path), parent)
    if form is None:
        raise RuntimeError(f"Could not load {filename}: {loader.errorString()}")
    return form


class ConversionWorker(QObject):
    progress = Signal(int, str)
    error = Signal(str)
    finished = Signal(int, str)

    def __init__(self, inputs, output, *, mode, include_time, metadata_format):
        super().__init__()
        self.inputs = tuple(inputs)
        self.output = output
        self.mode = mode
        self.include_time = include_time
        self.metadata_format = metadata_format
        self.cancelled = Event()
        self.last_progress = None

    def check_cancel(self):
        if self.cancelled.is_set():
            raise ConversionCancelled

    def report_progress(self, source, percent):
        update = (percent, str(source))
        if self.last_progress != update:
            self.last_progress = update
            self.progress.emit(*update)

    def report_message(self, message, is_error):
        if is_error:
            self.error.emit(message)

    @Slot()
    def run(self):
        try:
            counts = convert_batch(
                self.inputs, self.output, mode=self.mode, include_time=self.include_time,
                metadata_format=self.metadata_format, report=self.report_message,
                on_progress=self.report_progress, check_cancel=self.check_cancel,
            )
        except ConversionCancelled:
            self.finished.emit(130, "Conversion cancelled.")
        except Exception as error:
            self.error.emit(str(error))
            self.finished.emit(1, "Conversion failed.")
        else:
            self.finished.emit(int(bool(counts["failed"])), conversion_summary(counts))


class ConverterWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            (self.windowFlags() | Qt.WindowType.CustomizeWindowHint)
            & ~(Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowFullscreenButtonHint)
        )
        self.form = load_form("converter_widget.ui", self)
        self.options_popup = load_form("advanced_options.ui", self)
        self.options_popup.setWindowFlags(Qt.WindowType.Popup)
        self.setWindowTitle(self.form.windowTitle())
        self.setAcceptDrops(True)
        self.form.setAcceptDrops(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.form)

        self._thread = None
        self._worker = None
        self._close_when_finished = False
        self._result_folder = None
        self._conversion_output = None
        self._errors = []
        self._finished_result = None

        self.form.addFilesButton.clicked.connect(self.choose_files)
        self.form.addFolderButton.clicked.connect(self.choose_folder)
        self.form.removeInputsButton.clicked.connect(self.remove_inputs)
        self.form.inputsList.itemSelectionChanged.connect(self.update_controls)
        self.form.outputPathEdit.textChanged.connect(self.update_controls)
        self.form.chooseOutputButton.clicked.connect(self.choose_output)
        self.form.advancedOptionsButton.clicked.connect(self.toggle_advanced_options)
        self.form.convertButton.clicked.connect(self.start_conversion)
        self.form.cancelButton.clicked.connect(self.cancel_conversion)
        self.form.openOutputButton.clicked.connect(self.open_output)
        self.update_controls()
        self.resize(self.minimumSizeHint())

    def input_paths(self):
        return [
            Path(self.form.inputsList.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(self.form.inputsList.count())
        ]

    def add_paths(self, paths):
        if self._thread is not None:
            return

        existing = set(self.input_paths())
        added = []
        skipped = 0
        for path in map(Path, paths):
            try:
                path = path.expanduser().resolve(strict=True)
                supported = path.is_dir() or (path.is_file() and path.suffix.lower() in SUPPORTED)
            except (OSError, RuntimeError):
                supported = False
            if not supported:
                skipped += 1
                continue
            if path in existing:
                continue
            item = QListWidgetItem(path.name or str(path))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.form.inputsList.addItem(item)
            existing.add(path)
            added.append(path)

        if added and not self.form.outputPathEdit.text().strip():
            first = added[0]
            name = first.name if first.is_dir() else first.stem
            self.form.outputPathEdit.setText(str(first.parent / (name + "-export")))
        if skipped:
            self.form.statusLabel.setText(f"Skipped {skipped} unsupported or missing inputs.")
        elif added:
            self.form.statusLabel.setText("Ready to convert.")
        self.update_controls()

    def choose_files(self):
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED))
        files, _ = QFileDialog.getOpenFileNames(self, "Add files", "", f"Supported files ({extensions})")
        self.add_paths(files)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add folder")
        if folder:
            self.add_paths([folder])

    def remove_inputs(self):
        for item in self.form.inputsList.selectedItems():
            self.form.inputsList.takeItem(self.form.inputsList.row(item))
        if not self.form.inputsList.count():
            self.form.statusLabel.setText("Waiting to start")
        self.update_controls()

    def choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder", self.form.outputPathEdit.text())
        if folder:
            self.form.outputPathEdit.setText(folder)

    def open_output(self):
        if self._result_folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._result_folder)))

    @Slot()
    def toggle_advanced_options(self):
        popup = self.options_popup
        if popup.isVisible():
            popup.hide()
            return

        button = self.form.advancedOptionsButton
        popup.adjustSize()
        anchor = button.mapToGlobal(QPoint())
        screen = button.screen().availableGeometry()
        gap = 4
        bottom_limit = screen.bottom() - popup.height() + 1
        x = anchor.x() + button.width() - popup.width()
        y = anchor.y() + button.height() + gap
        if y > bottom_limit:
            y = anchor.y() - popup.height() - gap
        popup.move(
            max(screen.left(), min(x, screen.right() - popup.width() + 1)),
            max(screen.top(), min(y, bottom_limit)),
        )
        popup.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        popup.show()
        popup.metadataFormatCombo.setFocus(Qt.FocusReason.PopupFocusReason)

    def update_controls(self):
        form = self.form
        busy = self._thread is not None
        has_inputs = bool(form.inputsList.count())
        form.inputsStack.setCurrentIndex(int(has_inputs))
        for widget in (
            form.inputsList, form.addFilesButton, form.addFolderButton, form.outputPathEdit,
            form.chooseOutputButton, form.includeTimeCheckBox, form.advancedOptionsButton,
        ):
            widget.setEnabled(not busy)
        form.removeInputsButton.setEnabled(not busy and bool(form.inputsList.selectedItems()))
        form.convertButton.setEnabled(not busy and has_inputs and bool(form.outputPathEdit.text().strip()))
        form.cancelButton.setEnabled(busy and not self._worker.cancelled.is_set())
        form.openOutputButton.setEnabled(not busy and self._result_folder is not None)

    def dragEnterEvent(self, event):
        if self._thread is None and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths and self._thread is None:
            self.add_paths(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    @Slot()
    def start_conversion(self):
        form = self.form
        inputs = self.input_paths()
        output = form.outputPathEdit.text().strip()
        if self._thread is not None or not inputs or not output:
            return

        popup = self.options_popup
        popup.hide()
        self._conversion_output = Path(output).expanduser().absolute()
        self._result_folder = None
        self._errors = []
        self._finished_result = None
        form.statusLabel.setText("Finding files…")
        form.progressBar.setRange(0, 0)

        self._thread = QThread(self)
        self._worker = ConversionWorker(
            inputs, self._conversion_output, mode=("clean", "full")[popup.archiveModeCombo.currentIndex()],
            include_time=form.includeTimeCheckBox.isChecked(),
            metadata_format=("both", "json", "txt")[popup.metadataFormatCombo.currentIndex()],
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.show_progress)
        self._worker.error.connect(self.record_error)
        self._worker.finished.connect(self.record_result)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.finish_conversion)
        self._thread.finished.connect(self._thread.deleteLater)
        self.update_controls()
        self._thread.start()

    @Slot(int, str)
    def show_progress(self, percent, source):
        self.form.progressBar.setRange(0, 100)
        self.form.progressBar.setValue(percent)
        if not self._worker.cancelled.is_set():
            self.form.statusLabel.setText(f"{percent}%  {Path(source).name}")

    @Slot(str)
    def record_error(self, message):
        self._errors.append(message)

    @Slot(int, str)
    def record_result(self, status, message):
        self._finished_result = (status, message)

    @Slot()
    def finish_conversion(self):
        status, message = self._finished_result
        bar = self.form.progressBar
        if status != 130 and bar.maximum() == 100:
            bar.setValue(100)
        elif bar.maximum() == 0:
            bar.setRange(0, 100)
            bar.setValue(0)
        self.form.statusLabel.setText(message)
        if self._conversion_output.is_dir():
            self._result_folder = self._conversion_output
        self._thread = None
        self._worker = None
        self.update_controls()

        if self._close_when_finished:
            self.close()
        elif self._errors:
            dialog = QMessageBox(QMessageBox.Icon.Warning, "Conversion errors", message, parent=self)
            dialog.setDetailedText("\n".join(self._errors))
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.open()

    def cancel_conversion(self):
        if self._worker is not None:
            self._worker.cancelled.set()
            self.form.statusLabel.setText("Cancelling…")
            self.update_controls()

    def closeEvent(self, event):
        if self._thread is not None:
            self._close_when_finished = True
            self.cancel_conversion()
            event.ignore()
        else:
            event.accept()


def main() -> int:
    if sys.argv[1:2] == ["convert"]:
        return cli_main(sys.argv[1:])
    app = QApplication(sys.argv)
    app.setApplicationName("DXDataParser")
    window = ConverterWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
