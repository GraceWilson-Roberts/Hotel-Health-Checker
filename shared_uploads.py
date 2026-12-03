from dataclasses import dataclass
from io import BytesIO
import json
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd

from app_storage import data_directory, replace_file


UPLOAD_SLOTS = {"sales", "salus"}
FILE_TYPES = {".xlsx", ".csv"}


@dataclass(frozen=True)
class SharedUpload:
    name: str
    contents: bytes

    @property
    def is_csv(self):
        return self.name.lower().endswith(".csv")


def upload_path(slot):
    if slot not in UPLOAD_SLOTS:
        raise ValueError("Choose a sales or Salus file.")
    return data_directory() / "uploads" / f"{slot}.upload"


def read_shared_upload(slot):
    try:
        with upload_path(slot).open("rb") as file:
            metadata = json.loads(file.readline(4096))
            if not isinstance(metadata, dict) or not isinstance(metadata.get("name"), str):
                raise ValueError("Invalid upload metadata.")
            if Path(metadata["name"]).suffix.lower() not in FILE_TYPES:
                raise ValueError("Invalid upload format.")
            return SharedUpload(metadata["name"], file.read())
    except FileNotFoundError:
        return None
    except ValueError:
        raise ValueError("The saved upload could not be read.") from None


def save_shared_upload(slot, filename, contents):
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in name if char.isprintable())
    if not name or len(name) > 255 or Path(name).suffix.lower() not in FILE_TYPES:
        raise ValueError("Choose a CSV or .xlsx file with a valid filename.")
    upload = SharedUpload(name, contents)
    try:
        if upload.is_csv:
            # Read every chunk before replacing the currently shared file.
            with pd.read_csv(BytesIO(contents), dtype=str, keep_default_na=False, chunksize=10_000) as reader:
                for _ in reader:
                    pass
        else:
            with pd.ExcelFile(BytesIO(contents), engine="openpyxl") as workbook:
                if not workbook.sheet_names:
                    raise ValueError("The workbook has no sheets.")
                workbook.parse(workbook.sheet_names[0], nrows=1)
    except (ValueError, OSError, TypeError, BadZipFile, KeyError, SyntaxError):
        raise ValueError("The file could not be opened as a CSV or Excel workbook.") from None

    metadata = json.dumps({"name": name}, ensure_ascii=False).encode("utf-8") + b"\n"
    replace_file(upload_path(slot), metadata, contents)
    return upload
