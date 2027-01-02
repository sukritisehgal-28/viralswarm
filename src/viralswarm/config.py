from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Everything that differs between this Mac and the cloud comes from the environment."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    author_salt: str

    jetstream_url: str = "wss://jetstream.us-east.bsky.network/xrpc/network.bsky.jetstream.subscribeEvents"
    trends_url: str = "https://public.api.bsky.app/xrpc/app.bsky.unspecced.getTrends"
    gdelt_base: str = "https://data.gdeltproject.org/gdeltv2/"

    # The gate a story must pass before any model may be called.
    gate_min_sources: int = 2
    gate_min_authors: int = 25
    min_fit: float = 0.25                # replays: share of interests in common
    min_closeness: float = 0.15          # live stories: local text matching, then the model must agree
    # Bluesky counts as a second source once this many separate people share the story in a day.
    min_people: int = 5
    score_every_s: int = 300

    # Spending caps for model calls, checked before every call.
    lead_cap_usd: float = 0.50           # room for one Gemini idea and one rewrite; most leads use far less
    day_cap_usd: float = 1.00
    max_new_leads: int = 5               # at most this many new stories per run
    # low, medium or high. On medium, one idea in three spent its whole limit on thinking and was cut off (2 January 2027).
    writer_thinking: str = "low"

    # Deals. Live leads have no public source for someone's ordinary views, so opening offers assume this many.
    assumed_views: int = 60_000
    deal_url: str = "http://localhost:8081"      # where scripts/deal.sh opens the private page

    # Set on GCP only. The jobs and the topic go by their full names; the logins get limited access.
    claude_ready: bool = False           # true once a Claude key has been stored: the checks
    gemini_ready: bool = False           # true once a Gemini key has been stored: the writer
    pipeline_job: str = ""
    pages_job: str = ""
    crm_job: str = ""                    # set once a HubSpot key has been stored
    events_topic: str = ""               # the Pub/Sub topic that feeds the data warehouse
    dashboard_login: str = ""
    fetcher_login: str = ""
    deal_login: str = ""
    crm_login: str = ""


class WebSettings(BaseSettings):
    """The dashboard, the deal page and the HubSpot sync get the database address only, never the salt that protects account IDs."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str


def settings() -> Settings:
    return Settings()
