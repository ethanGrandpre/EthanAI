"""Create the portable archive and checksums from a Windows build."""

import hashlib
import shutil
from pathlib import Path


def main():
    release = Path("release")
    installer = release / "EthanAI-Setup.exe"
    executable = Path("dist/EthanAI/EthanAI.exe")
    if not installer.is_file() or not executable.is_file():
        raise FileNotFoundError("Expected both the Inno Setup installer and the PyInstaller executable.")
    portable = Path(shutil.make_archive(str(release / "EthanAI-Portable"), "zip", root_dir="dist", base_dir="EthanAI"))
    with (release / "SHA256SUMS.txt").open("w", encoding="ascii", newline="\n") as checksums:
        for asset in (installer, portable):
            with asset.open("rb") as file:
                checksum = hashlib.file_digest(file, "sha256").hexdigest()
            print(f"{checksum}  {asset.name}", file=checksums)


if __name__ == "__main__":
    main()
