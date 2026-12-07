from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class SetupRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=256)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=6, max_length=256)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=256)
    is_admin: bool = False


class UpdateUserRequest(BaseModel):
    is_admin: bool | None = None
    password: str | None = Field(default=None, min_length=6, max_length=256)


class PasskeyRegisterOptionsRequest(BaseModel):
    name: str = Field(default="Passkey", min_length=1, max_length=80)


class PasskeyRegisterVerifyRequest(BaseModel):
    challenge_id: str
    name: str = Field(default="Passkey", min_length=1, max_length=80)
    credential: dict[str, Any]


class PasskeyLoginOptionsRequest(BaseModel):
    username: str | None = None


class PasskeyLoginVerifyRequest(BaseModel):
    challenge_id: str
    credential: dict[str, Any]


class RingMediaRequest(BaseModel):
    volume: int | None = Field(default=None, ge=0, le=100)


class RingTollRequest(BaseModel):
    media_id: int
    count: int = Field(default=1, ge=1, le=100)
    interval_sec: float = Field(default=3.0, ge=0.2, le=60.0)
    volume: int | None = Field(default=None, ge=0, le=100)


class MuteRequest(BaseModel):
    muted: bool | None = None
    minutes: int | None = Field(default=None, ge=1, le=1440)


class VolumeRequest(BaseModel):
    volume: int = Field(ge=0, le=100)


class ClockConfigUpdate(BaseModel):
    enabled: bool
    active_start: str = Field(pattern=r"^\d{2}:\d{2}$")
    active_end: str = Field(pattern=r"^\d{2}:\d{2}$")
    quarter_enabled: bool
    q1_media_id: int | None = None
    q2_media_id: int | None = None
    q3_media_id: int | None = None
    q4_media_id: int | None = None
    hourly_enabled: bool
    strike_media_id: int | None = None
    strike_interval_sec: float = Field(default=2.5, ge=0.5, le=15.0)
    clock_volume: int = Field(default=80, ge=0, le=100)


class ScheduleSeasonTargetIn(BaseModel):
    profile_slug: str = Field(min_length=1, max_length=64)
    target_type: Literal["media", "playlist"]
    target_id: int
    volume: int | None = Field(default=None, ge=0, le=100)


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    days_of_week: str = Field(default="0,1,2,3,4,5,6")
    time_hhmm: str = Field(pattern=r"^\d{2}:\d{2}$")
    target_type: Literal["media", "playlist"]
    target_id: int
    profile_slug: str = Field(default="all")
    volume: int = Field(default=80, ge=0, le=100)
    priority: int = Field(default=60, ge=1, le=99)
    season_targets: list[ScheduleSeasonTargetIn] = Field(default_factory=list)


class QuickRingIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    icon: str = Field(default="bell", max_length=32)
    target_type: Literal["media", "playlist", "toll"]
    target_id: int
    toll_count: int = Field(default=1, ge=1, le=100)
    toll_interval_sec: float = Field(default=3.0, ge=0.2, le=60.0)
    volume: int = Field(default=85, ge=0, le=100)
    position: int = Field(default=0, ge=0)


class LiturgicalProfileIn(BaseModel):
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=255)
    is_silent: bool = False
    default_volume: int = Field(default=80, ge=0, le=100)


class CalendarOverrideIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    date_mmdd_or_iso: str = Field(min_length=4, max_length=16)
    is_annual: bool = False
    override_type: Literal["profile", "event", "mute"]
    profile_slug: str | None = None
    time_hhmm: str | None = None
    target_type: Literal["media", "playlist"] | None = None
    target_id: int | None = None
    volume: int = Field(default=80, ge=0, le=100)


class MuteWindowIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    is_recurring: bool = True
    days_of_week: str = "0,1,2,3,4,5,6"
    start_time: str | None = None
    end_time: str | None = None
    start_datetime: str | None = None
    end_datetime: str | None = None


class PlaylistItemIn(BaseModel):
    media_id: int
    gap_sec: float = Field(default=1.0, ge=0.0, le=60.0)


class PlaylistIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=255)
    play_mode: Literal["sequential", "rotate_one", "shuffle_one", "shuffle_all"] = "sequential"
    play_count: int = Field(default=1, ge=1, le=20)
    lead_in_media_id: int | None = None
    lead_in_gap_sec: float = Field(default=2.0, ge=0.0, le=60.0)
    items: list[PlaylistItemIn] = Field(default_factory=list)


class MediaUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: str | None = Field(default=None, min_length=1, max_length=80)


class SettingsUpdate(BaseModel):
    master_volume: int | None = Field(default=None, ge=0, le=100)
    master_mute: bool | None = None
    audio_device: str | None = None
    fiio_vid: str | None = None
    preroll_ms: int | None = Field(default=None, ge=0, le=5000)
    tail_ms: int | None = Field(default=None, ge=0, le=5000)
    keepalive_enabled: bool | None = None
    default_soundfont_id: str | None = None
    timezone: str | None = None
    liturgical_tradition: str | None = None
    midi_bell_remap: bool | None = None
