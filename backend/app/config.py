from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    data_dir: Path
    rp_id: str | None
    origin: str | None
    fiio_vid: str

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ecarillon.db"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def builtin_dir(self) -> Path:
        return self.data_dir / "builtin"

    @property
    def preview_cache_dir(self) -> Path:
        return self.data_dir / "preview_cache"


def load_config() -> Config:
    base_dir = Path(__file__).resolve().parent.parent
    data_dir = Path(os.environ.get("ECARILLON_DATA_DIR", str(base_dir / "data"))).resolve()
    return Config(
        host=os.environ.get("ECARILLON_HOST", "0.0.0.0"),
        port=int(os.environ.get("ECARILLON_PORT", "8080")),
        data_dir=data_dir,
        rp_id=os.environ.get("ECARILLON_RP_ID") or None,
        origin=os.environ.get("ECARILLON_ORIGIN") or None,
        fiio_vid=os.environ.get("ECARILLON_FIIO_VID", "2972").lower(),
    )
