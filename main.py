import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ethanai.core import asset_path
from ethanai.ui import MainWindow


def main():
    if sys.platform == "win32":
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("EthanAI.Desktop")
    app = QApplication(sys.argv)
    app.setApplicationName("EthanAI")
    app.setOrganizationName("EthanAI")
    app.setWindowIcon(QIcon(str(asset_path("ethanai.ico"))))
    window = MainWindow()
    window.show()
    if "--smoke-test" in sys.argv:
        QTimer.singleShot(600, window.close)
    elif not os.environ.get("ETHANAI_TEST_DATA"):
        QTimer.singleShot(350, window.startup)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
