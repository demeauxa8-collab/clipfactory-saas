import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import models_lock


def _locked(stage: str):
    return Field(default_factory=lambda: models_lock.stage_model(stage))


def _bundled_tool(name: str) -> str:
    """The console script installed next to this interpreter, else the bare name."""
    candidate = Path(sys.executable).parent / name
    return str(candidate) if candidate.is_file() else name


# apps/worker/native/bin: compiled on each Mac by scripts/build_native.sh.
_NATIVE_BIN = Path(__file__).resolve().parents[1] / "native" / "bin"


class Settings(BaseSettings):
    # A refusal at the start goes to a log: it names the setting, never what it holds.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    # DB / Redis
    database_url: str
    redis_url: str = "redis://localhost:6379/0"

    # Storage backend: "r2" (prod) uploads to Cloudflare R2; "local" (dev)
    # copies clips into storage_local_dir so the pipeline runs without R2 creds.
    storage_backend: Literal["r2", "local"] = "r2"
    storage_local_dir: str = ""

    # R2
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_clips: str = "clipfactory-clips"
    r2_endpoint_url: str = ""

    # ---------------- Providers ----------------

    # Transcription. Every model default below comes from
    # apps/worker/models.lock.toml (the single source of truth); env vars still
    # override a stage for one host. Production transcribes through OpenRouter
    # (openai/whisper-large-v3). OpenAI direct (whisper-1, retiring 2027-02-26)
    # is only the documented fallback, so its key is optional unless
    # ASR_BACKEND=openai.
    asr_backend: Literal["openai", "mlx_whisper", "openrouter"] = "openrouter"
    openrouter_transcribe_model: str = _locked("transcription")
    openai_api_key: str = ""
    openai_transcribe_model: str = _locked("transcription_fallback")
    mlx_whisper_model: str = _locked("transcription_local")
    # Fall back to OpenAI when the primary ASR fails; effective only when
    # OPENAI_API_KEY is set (otherwise the primary error is raised as is).
    asr_fallback_to_openai: bool = True

    # Primary LLM stack (OpenRouter — text + vision deep + vision cheap)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_http_referer: str = "https://www.clipsfactory.app"
    openrouter_app_name: str = "ClipFactory"

    # A dead or expired ID returns a 400 and the job silently falls through to
    # the fallback provider: keep the lock free of models with an announced
    # expiry. Vision cost scales with our own frame size (ffmpeg.extract_frame
    # caps frames at 512 px wide) — see docs/model-landscape.md §6.
    primary_text_model: str = _locked("text")
    primary_vision_deep_model: str = _locked("vision_deep")
    vision_cheap_model: str = _locked("vision_cheap")

    # Fallback / eval stack (Anthropic)
    anthropic_api_key: str = ""
    fallback_text_model: str = _locked("fallback_text")
    fallback_vision_model: str = _locked("fallback_vision")

    # Clip judge: sends each rendered clip as native video to the judge model.
    # Off by default; it is a paid call per delivered clip.
    clip_judge_enabled: bool = False
    clip_judge_model: str = _locked("clip_judge")
    clip_judge_max_video_mb: float = 18.0

    # Fallback toggle and eval sampling
    enable_fallback: bool = True
    eval_sample_rate: float = 0.0   # 0..1, fraction of jobs that run secondary in parallel for A/B

    # ---------------- Worker ----------------

    # Videos made at once, each by its own process (side_by_side.py).
    worker_concurrency: int = Field(default=1, ge=1)
    worker_tmp_dir: str = "/tmp/clipfactory"
    worker_state_dir: str = ""
    worker_poll_interval: int = 2
    # With less free room than this for each video made at once, none is started: a long one
    # takes several GB, and a full disk would lose them one after the other.
    min_free_disk_gb: float = Field(default=10.0, ge=0)
    # On: under twice that room, the worker removes the closed list of disk_room.py.
    # Off: it removes nothing, a person decides (ops/macos/disk_report.py says what is there).
    disk_cleaning_enabled: bool = False
    # Days after which a page somebody opened is forgotten, once a day. 0: nothing is taken away.
    visits_kept_days: int = Field(default=0, ge=0)
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    # Defaults to the yt-dlp pinned in this environment (requirements.lock), so
    # an unset YT_DLP_BIN runs the reviewed version rather than whatever the
    # system PATH happens to carry. YT_DLP_BIN still overrides it.
    yt_dlp_bin: str = Field(default_factory=lambda: _bundled_tool("yt-dlp"))
    # Faces are measured on the chosen shots to centre the 9:16 crop on who speaks
    # (pipeline/face_map.py). Off, or without the tool, the crop is centred where the
    # vision model says.
    face_map_enabled: bool = True
    facemap_bin: str = str(_NATIVE_BIN / "facemap")
    # Laughs are heard by the classifier of macOS (pipeline/sound_marks.py). Without the
    # tool, the sound marks only miss the laughs.
    soundmap_bin: str = str(_NATIVE_BIN / "soundmap")
    # The words are heard again by the speech models of macOS 26 (pipeline/word_clock.py), to
    # know when each one is said. The editor does not start without it (pipeline/v4/ready.py).
    wordmap_bin: str = str(_NATIVE_BIN / "wordmap")
    # Bound stalled decoders/downloaders and reap their children on cancellation.
    subprocess_timeout_seconds: float = 900.0
    # Optional browser to pull YouTube cookies from (e.g. "chrome") — helps dodge
    # 403 bot-blocks when downloading. Empty disables the flag.
    yt_dlp_cookies_from_browser: str = ""
    # Highest source resolution requested from yt-dlp. The 9:16 crop keeps ~31%
    # of a 16:9 frame: 1080p gives it 607 px of real width instead of 405 px.
    source_max_height: int = Field(default=1080, ge=240, le=2160)
    # Retention: when an attempt ends (completed or failed), its working
    # directory and the downloaded source are deleted; delivered clips and their
    # manifests stay in storage. KEEP_SOURCES=true moves the source aside first
    # (into KEPT_SOURCES_DIR, default <WORKER_TMP_DIR>/kept-sources) for debugging.
    keep_sources: bool = False
    kept_sources_dir: str = ""

    # ---------------- Pipeline routing ----------------

    # Below this duration in seconds: simple single-window pipeline.
    # At/above: story-first multi-segment pipeline.
    story_pipeline_threshold_seconds: int = 300
    # Moment selection. "legacy" = the story-arc / simple selectors above.
    # "editorial" = method B1 (punctuated phrase IDs, separate audit,
    # re-selection rounds; pipeline/editorial.py). "montage" = scout the
    # moments, edit each one with a clipper's tools, watch the result, retouch
    # (pipeline/moment_scout.py, montage_editor.py, clip_review.py). "v4" = the editor: a
    # campaign for each video, stories told in two versions, rendered from timelines
    # (pipeline/v4/).
    selection_method: Literal["legacy", "editorial", "montage", "v4"] = "v4"
    # Montage method only; empty = the primary text model (viewer: the clip
    # judge's native-video model).
    montage_scout_model: str = ""
    montage_editor_model: str = ""
    montage_editor_effort: Literal["low", "medium", "high"] = "medium"
    montage_retouch_model: str = ""  # second edits; empty = the editor's
    montage_judge_model: str = ""
    montage_viewer_model: str = ""
    # Second edits after watching, per clip asked for (0 = deliver the first).
    montage_retouches: int = Field(default=1, ge=0, le=2)
    # Messages for the clients an account wants to win (app/prospecting). Empty: nobody asks for
    # any, and their tables are never read. The API and the site hold the same setting.
    prospects_for: str = ""
    # The editor (SELECTION_METHOD=v4, pipeline/v4/): who looks up the people of the video, who
    # reads, writes, cuts and judges, and who writes the first seconds.
    campaign_model: str = _locked("campaign")
    editor_model: str = _locked("editor")
    editor_opening_model: str = _locked("editor_opening")
    # Pairs of real clips with the one that did better, which its judge reads before it decides.
    # They quote other people's videos, kept out of this repository. Empty: it judges without.
    editor_pairs_file: str = ""
    # The beats it may lay under a clip, with their catalogue.json (pipeline/v4/music.py): licensed
    # files, kept out of this repository. No job reads this yet: a clip never has music.
    beats_dir: str = ""
    # Whose clips keep what it takes to put a word right after delivery (pipeline/corrections.py):
    # nobody's when empty, "everyone", or account ids separated by commas. The API and the site
    # read the same setting.
    corrections_for: str = ""

    # ---------------- Letters ----------------

    # The e-mail that says a video is over (letters.py). For whom: "everyone", or the ids of some
    # accounts between commas. Empty, or without the key: nobody is written to. The site reads the
    # same switch (LETTERS_FOR) before it promises a letter.
    letters_for: str = ""
    resend_api_key: str = ""
    letters_from: str = "ClipFactory <clips@clipsfactory.app>"
    letters_reply_to: str = ""
    # Of the hundred e-mails a day of the free plan, the links people sign in with keep the rest.
    letters_per_day: int = Field(default=40, ge=0)
    site_url: str = "https://www.clipsfactory.app"

    # ---------------- App ----------------

    env: Literal["dev", "prod"] = "dev"
    log_level: str = "INFO"

    # Analytics — first-party always on; PostHog mirror optional (empty key = off)
    posthog_api_key: str = ""
    posthog_host: str = "https://eu.posthog.com"

    # ---------------- Cost model (cents) ----------------

    # Left unset, each is derived from models.lock.toml prices for the model
    # actually configured for that stage. Used for cost logging only.
    cost_transcribe_cents_per_min: float | None = None
    cost_vision_cheap_cents_per_frame: float | None = None
    cost_vision_deep_cents_per_frame: float | None = None
    cost_text_cents_per_1k_tokens: float | None = None

    def corrects_for(self, user_id: str) -> bool:
        return self._includes(self.corrections_for, user_id)

    @staticmethod
    def _includes(selection: str, user_id: str) -> bool:
        accounts = {account.strip() for account in selection.split(",")} - {""}
        return bool(accounts & {"everyone", user_id})

    @property
    def writes_letters(self) -> bool:
        return bool(self.letters_for.strip() and self.resend_api_key)

    @property
    def accounts_written_to(self) -> list[str] | None:
        """None: every account."""
        chosen = [name for name in map(str.strip, self.letters_for.split(",")) if name]
        return None if "everyone" in chosen else chosen

    @property
    def needed_models(self) -> frozenset[str]:
        """The models without which the chosen method makes no clip."""
        if self.selection_method == "v4":
            return frozenset({self.campaign_model, self.editor_model, self.editor_opening_model})
        return frozenset({self.primary_text_model})

    @property
    def has_full_fallback(self) -> bool:
        """Another provider can both transcribe and analyze when the main one refuses."""
        return bool(
            self.enable_fallback and self.anthropic_api_key
            and self.asr_fallback_to_openai and self.openai_api_key
        )

    @model_validator(mode="after")
    def _derive_costs(self) -> "Settings":
        if self.asr_backend == "openai" and not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when ASR_BACKEND=openai")
        if self.storage_backend == "local" and not self.storage_local_dir:
            raise ValueError("STORAGE_LOCAL_DIR is required for local storage")
        if self.storage_backend == "r2" and not all(
            (self.r2_account_id, self.r2_access_key_id,
             self.r2_secret_access_key, self.r2_endpoint_url)
        ):
            raise ValueError("R2 credentials are required for R2 storage")
        if self.editor_pairs_file and not Path(self.editor_pairs_file).is_file():
            raise ValueError("EDITOR_PAIRS_FILE does not exist")
        if self.cost_transcribe_cents_per_min is None:
            self.cost_transcribe_cents_per_min = models_lock.transcribe_cents_per_minute(
                self.openrouter_transcribe_model
                if self.asr_backend == "openrouter"
                else self.openai_transcribe_model
            )
        if self.cost_vision_cheap_cents_per_frame is None:
            self.cost_vision_cheap_cents_per_frame = models_lock.vision_cents_per_frame(
                self.vision_cheap_model, deep=False
            )
        if self.cost_vision_deep_cents_per_frame is None:
            self.cost_vision_deep_cents_per_frame = models_lock.vision_cents_per_frame(
                self.primary_vision_deep_model, deep=True
            )
        if self.cost_text_cents_per_1k_tokens is None:
            self.cost_text_cents_per_1k_tokens = models_lock.text_cents_per_1k_tokens(
                self.primary_text_model
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
