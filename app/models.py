"""Pydantic models for settings, embed specs, templates and panels.

The :class:`EmbedSpec` is the heart of the "fully customizable embed" feature:
every embed the bot posts is described by one of these, with ``{{token}}``
placeholders that are resolved against live Jellyfin data at render time.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PANEL_TYPES = ("now_playing", "storage", "server_status", "announcement", "custom")
PanelType = Literal["now_playing", "storage", "server_status", "announcement", "custom"]

# Jellyfin brand colours, handy defaults for the builder.
JELLYFIN_BLUE = "#00A4DC"
JELLYFIN_PURPLE = "#AA5CC3"
DISCORD_BLURPLE = "#5865F2"
# The Mix look (see branding/design-system): the logo's cyan for live things, status colours
# for health, grey for paused or idle. Built-in Discord messages use only these.
MIX_SIGNAL = "#3FD0FF"
MIX_IDLE = "#868C99"
MIX_OK = "#3BE0A1"
MIX_WARN = "#FFB23F"
MIX_CRIT = "#FF6B7A"


class Settings(BaseModel):
    """User-editable settings (persisted as one JSON row in the DB)."""

    jellyfin_internal_url: str = "http://jellyfin:8096"
    jellyfin_public_url: str = ""
    jellyfin_api_key: str = ""
    # Optional deep-link override (e.g. Moonfin). Placeholders: {id}, {server_id},
    # {public}. Empty = default Jellyfin web: {public}/web/#/details?id={id}
    deep_link_template: str = ""
    link_label: str = ""                    # media-server link label (e.g. "Home Media"); blank = "Jellyfin"
    storage_paths: list[str] = Field(default_factory=lambda: ["/media"])
    authorized_user_ids: list[int] = Field(default_factory=list)
    default_interval: int = 30
    tz: str = "UTC"
    # display + tracking preferences (Jellystat parity)
    hour_format: str = "24"                # "12" or "24"
    recorder_interval: int = 20            # seconds between /Sessions samples
    library_sync_hours: int = 6            # hours between full library scans
    untracked_user_ids: list[str] = Field(default_factory=list)  # Jellyfin user IDs to ignore
    excluded_libraries: list[str] = Field(default_factory=list)  # library names to skip syncing/tracking
    backup_hours: int = 0                  # scheduled DB backups every N hours (0 = disabled)
    backup_keep: int = 7                   # how many scheduled backups to retain
    server_type: str = "jellyfin"          # Marquee is for Jellyfin; "emby" is kept so old saved settings load (see client._auth_headers)
    geolite_db_path: str = ""              # optional path to a MaxMind GeoLite2-City.mmdb for IP geo
    seerr_url: str = ""                     # Seerr base URL (without /api/v1)
    seerr_api_key: str = ""                 # Seerr API key
    # Sonarr & Radarr: "New on the server" posts for Discord (app/arr). In the desktop app the keys
    # are DPAPI-encrypted at rest (AppState.save_settings).
    sonarr_url: str = ""                    # e.g. http://sonarr:8989
    sonarr_api_key: str = ""
    radarr_url: str = ""                    # e.g. http://radarr:7878
    radarr_api_key: str = ""
    arrivals_hold_new: bool = True          # hold a new show until every episode is in
    arrivals_quiet_days: int = 3            # post a held show anyway after this many days with no imports
    arrivals_series: bool = True            # post New series
    arrivals_seasons: bool = True           # post New season
    arrivals_episodes: bool = True          # post New episode(s)
    arrivals_movies: bool = True            # post New movie
    # Update notices: ask GitHub once a day whether a newer Marquee is out (app/updates.py)
    update_check: bool = True
    # live sessions over Jellyfin's websocket (falls back to polling on its own)
    live_sessions: bool = True
    # drive & RAID health (reads /sys inside the container; see stats/health.py)
    health_enabled: bool = True
    health_interval: int = 60               # seconds between checks (30 s while a rebuild/check runs)
    health_alert_channel_id: str = ""       # Discord channel for alerts; blank = no bot alerts
    health_alert_mention: str = ""          # prefixed to critical alerts, e.g. "@here" or "<@&role-id>"
    health_temp_warn: int = 50              # °C — warn when a drive reaches this
    health_space_warn: int = 90             # % used — warn when a storage path reaches this
    health_hide_small_arrays: bool = True   # hide arrays < 16 GB (Synology's DSM system/swap mirrors)
    health_notify_checks: bool = True       # also announce the monthly consistency check start/finish


class BarStyle(BaseModel):
    width: int = 20
    filled: str = "█"
    empty: str = "░"
    show_pct: bool = True
    prefix: str = ""
    suffix: str = ""


class EmbedField(BaseModel):
    name: str = ""
    value: str = ""
    inline: bool = False


class ButtonResponseEmbed(BaseModel):
    """One embed sent privately after an interaction button is clicked."""

    title: str = ""
    url: str = ""
    description: str = ""
    color: str = DISCORD_BLURPLE
    author_name: str = ""
    author_url: str = ""
    author_icon: str = ""
    image_url: str = ""
    image_upload: str = ""
    thumbnail_url: str = ""
    thumbnail_upload: str = ""
    footer_text: str = ""
    footer_icon: str = ""
    show_timestamp: bool = False
    fields: list[EmbedField] = Field(default_factory=list)


class EmbedButton(BaseModel):
    """A Discord message component button configured in the embed builder.

    Link buttons open a URL. Interaction buttons use ``custom_id`` and return
    one or more configured embeds privately to the member who clicked them.
    ``response_title``/``response`` remain as a backwards-compatible simple
    response mode for older templates.
    """

    label: str = "Button"
    style: Literal["primary", "secondary", "success", "danger", "link"] = "primary"
    emoji: str = ""
    url: str = ""
    custom_id: str = ""
    response_title: str = ""
    response: str = ""
    response_embeds: list[ButtonResponseEmbed] = Field(default_factory=list)
    row: int = 1
    disabled: bool = False


class EmbedSpec(BaseModel):
    """A fully-templated Discord embed. Strings may contain ``{{tokens}}``."""

    # --- generic embed properties (apply to every panel type) ---
    title: str = ""
    url: str = ""
    description: str = ""
    color: str = JELLYFIN_BLUE
    author_name: str = ""
    author_url: str = ""
    author_icon: str = ""
    thumbnail_mode: Literal["none", "poster", "url", "upload"] = "none"
    thumbnail_url: str = ""
    thumbnail_upload: str = ""
    image_mode: Literal["none", "poster", "url", "upload"] = "none"
    image_url: str = ""
    image_upload: str = ""
    top_image_mode: Literal["none", "url", "upload"] = "none"
    top_image_url: str = ""
    top_image_upload: str = ""
    footer_text: str = ""
    footer_icon: str = ""
    show_timestamp: bool = True
    fields: list[EmbedField] = Field(default_factory=list)
    buttons: list[EmbedButton] = Field(default_factory=list)
    bar: BarStyle = Field(default_factory=BarStyle)

    # --- now_playing specific ---
    np_layout: Literal["fields", "lines", "cards"] = "cards"
    np_header: str = ""
    np_session_line: str = ""
    np_field_name: str = ""
    np_field_value: str = ""
    np_card_body: str = ""  # description template for one rich card (cards layout)
    np_card_title: str = "{{np.display_title}}"  # title of one rich card (links to the item)
    np_paused_color: str = ""  # card colour while paused, and for the "nobody is watching" card; blank = color
    np_show_backdrop: bool = True
    np_bar_style: Literal["image", "unicode"] = "image"  # media play-head PNG (needs Attach Files) or text bar
    np_bar_accent: str = ""  # blank = embed color
    np_image_height: int = 300
    np_bar_knob: bool = True
    np_empty_text: str = "Nothing is playing right now."
    np_show_poster: bool = True
    np_link_buttons: bool = True
    np_max_sessions: int = 10

    # --- storage specific ---
    st_field_name: str = ""
    st_field_value: str = ""
    st_inline: bool = False
    st_bar_style: Literal["image", "unicode"] = "image"  # smooth PNG bars or text bars
    st_bar_track: str = "#1e1f22"
    st_bar_fill: str = ""  # blank = auto colour by fullness (green/amber/red)
    st_bar_height: int = 22
    st_bar_rounded: bool = True
    st_image_width: int = 640

    # --- server_status (merged: status + libraries + storage) ---
    srv_status_color: bool = False  # colour the embed by server.state (healthy / needs a look / broken)
    srv_show_storage: bool = True
    srv_show_libraries: bool = True
    srv_libraries: list[str] = Field(default_factory=list)  # library names to include; empty = all
    srv_lib_field_name: str = ""
    srv_lib_field_value: str = ""
    srv_lib_inline: bool = True

    model_config = {"extra": "ignore"}


class Template(BaseModel):
    id: int | None = None
    name: str
    type: PanelType
    spec: EmbedSpec = Field(default_factory=EmbedSpec)
    created_at: str | None = None
    updated_at: str | None = None


class Panel(BaseModel):
    id: int | None = None
    name: str
    type: PanelType
    channel_id: str
    message_id: str | None = None
    template_id: int | None = None
    interval: int = 30
    enabled: bool = True
    last_render_hash: str | None = None


def default_spec(panel_type: str) -> EmbedSpec:
    """A good-looking starting point for each panel type."""
    if panel_type == "now_playing":
        return EmbedSpec(
            title="",
            color=MIX_SIGNAL,
            np_paused_color=MIX_IDLE,
            np_layout="cards",
            np_bar_style="image",
            author_name="{{np.state_word}}",
            np_card_title="{{np.headline}}",
            np_card_body="{{np.subtitle}}\n{{np.playback_line}}\n{{np.links_short}}",
            np_show_backdrop=True,
            np_field_name="{{np.headline}}",
            np_field_value="{{np.subtitle}}\n{{np.playback_line}}\n{{np.bar}} `{{np.position_h}} / {{np.runtime_h}}`",
            np_session_line="**[{{np.headline}}]({{np.link}})** · {{np.subtitle}}\n{{np.bar}} `{{np.percent}}%`",
            np_empty_text="**Nobody is watching right now.** {{last.sentence}}",
            np_image_height=400,
            np_show_poster=True,
            np_link_buttons=True,
            footer_text="{{np.card_footer}}",
            show_timestamp=True,
            bar=BarStyle(width=18, show_pct=True),
        )
    if panel_type == "storage":
        return EmbedSpec(
            title="Storage",
            color=MIX_SIGNAL,
            author_name="{{server.name}}",
            description="**{{storage.free_h}} free** of {{storage.total_h}}",
            st_field_name="{{path.label}}",
            st_field_value="{{path.bar}}\n{{path.free_h}} free of {{path.total_h}} · {{path.percent}}% used",
            st_inline=False,
            st_bar_track="#23262E",
            st_bar_fill=MIX_SIGNAL,
            st_bar_height=8,
            footer_text="{{server.name}}",
            show_timestamp=True,
            bar=BarStyle(width=24, show_pct=True),
        )
    if panel_type == "server_status":
        return EmbedSpec(
            author_name="{{server.name}}",
            title="{{server.verdict}}",
            color=MIX_OK,
            srv_status_color=True,
            description="{{server.sentence}}",
            fields=[
                EmbedField(name="Streaming", value="{{server.stream_count}} · {{server.direct_count}} direct", inline=True),
                EmbedField(name="Bandwidth", value="{{server.bandwidth}}", inline=True),
                EmbedField(name="Drives", value="{{health.short}}", inline=True),
                EmbedField(name="Movies", value="{{library.movies_h}}", inline=True),
                EmbedField(name="Shows", value="{{library.series_h}} · {{library.episodes_h}} episodes", inline=True),
                EmbedField(name="Plays · 30 days", value="{{stats.plays_30d}}", inline=True),
            ],
            srv_show_libraries=False,
            srv_lib_field_name="{{lib.name}}",
            srv_lib_field_value="**{{lib.count}}** {{lib.unit}}",
            srv_lib_inline=True,
            srv_show_storage=True,
            st_bar_style="image",
            st_bar_track="#23262E",
            st_bar_fill=MIX_SIGNAL,
            st_bar_height=8,
            st_field_name="{{path.label}}",
            st_field_value="{{path.bar}}\n{{path.free_h}} free of {{path.total_h}}",
            footer_text="Jellyfin {{server.version}}",
            show_timestamp=True,
            bar=BarStyle(width=24, show_pct=True),
        )
    if panel_type == "announcement":
        return EmbedSpec(
            title="Title of your announcement",
            color=MIX_SIGNAL,
            author_name="{{server.name}}",
            description=(
                "Write your message here. Live numbers work too: **{{server.stream_count}}** streaming now, "
                "**{{library.movies}}** movies, **{{storage.free_h}}** free."
            ),
            footer_text="{{server.name}}",
            show_timestamp=True,
        )
    # custom / fallback
    return EmbedSpec(
        title="My embed",
        color=MIX_SIGNAL,
        description=(
            "Edit me in the builder.\n\n"
            "There are **{{server.stream_count}}** active streams and **{{storage.free_h}}** free.\n\n"
            "Use the token palette to insert live data anywhere."
        ),
        show_timestamp=True,
    )
