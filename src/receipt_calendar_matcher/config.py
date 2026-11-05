from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class AppConfig:
    root_dir: Path
    data: dict[str, Any]

    @property
    def receipt_drop_folder(self) -> Path:
        return Path(self.data["receipt_drop_folder"]).expanduser()

    @property
    def archive_root_folder(self) -> Path:
        return Path(self.data["archive_root_folder"]).expanduser()

    def path_from_root(self, key: str) -> Path:
        value = self.data["processing"][key]
        path = Path(value).expanduser()
        if path.is_absolute():
            return path
        return self.root_dir / path


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path).expanduser().resolve()
    with config_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    data["processing"]["move_processed_files"] = False
    state_path = (config_path.parent / data["processing"]["local_state_file"]).resolve()
    if not state_path.is_relative_to(config_path.parent):
        raise ValueError("State must remain inside the text workspace")
    return AppConfig(root_dir=config_path.parent, data=data)
