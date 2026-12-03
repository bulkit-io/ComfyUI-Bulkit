# ComfyUI-Bulkit — Architecture & Implementation Plan

Official ComfyUI custom node pack for [Bulkit](https://bulkit.io) — upload AI-generated images & videos directly from ComfyUI workflows and draft, schedule, or publish across 12 social platforms (`x`, `linkedin`, `linkedin_page`, `instagram`, `facebook`, `threads`, `tiktok`, `youtube`, `vimeo`, `pinterest`, `bluesky`, `reddit`).

---

## 1. Goals & Best Practices

1. **Zero Secret Leaks in Shared Workflows:** ComfyUI embeds widget values into saved PNG metadata and workflow JSON. Users must never be forced to paste `bk_live_...` keys into node widgets. Credentials resolve in priority order:
   1. Explicit non-empty `api_key` argument (for headless/serverless overrides only)
   2. `BULKIT_API_KEY` environment variable (+ optional `BULKIT_BASE_URL`)
   3. Local user credentials file (`~/.config/bulkit-comfyui/credentials.json`, permissions `0o600`, configurable via `BULKIT_COMFY_CONFIG_DIR`) managed from ComfyUI Settings.
2. **Safe by Default:** `BulkitCreatePost` defaults to `intent = "draft"` and exposes an `enabled` toggle so creators iterating on prompts/seeds never accidentally blast unfinished renders to live social accounts. Test keys (`bk_test_...`) are detected and surfaced clearly.
3. **Reuse Official `bulkit` Python SDK (`bulkit>=0.1.1`):** Do not reimplement HTTP transport, pagination, multipart uploads, retries, or error parsing. Use `bulkit.Bulkit` / `bulkit.AsyncBulkit` and typed models/exceptions.
4. **Broad ComfyUI Compatibility:**
   - Export ComfyUI **V1** `NODE_CLASS_MAPPINGS`, `NODE_DISPLAY_NAME_MAPPINGS`, and `WEB_DIRECTORY = "./web/js"` so the pack runs on every ComfyUI install (local, Desktop, RunPod, ComfyDeploy, Comfy Cloud) without breaking on older pinned images, and serves `web/js/bulkit.js` at `/extensions/<pack>/bulkit.js` so `../../scripts/app.js` resolves to `/scripts/app.js`.
   - Keep node execution logic in pure, framework-agnostic service functions (`bulkit_comfy/media.py`, `bulkit_comfy/client.py`, `bulkit_comfy/auth.py`) so adding a V3 `comfy_entrypoint` adapter later is trivial.
   - Lazy-import heavy runtime dependencies (`torch`, `numpy`, `PIL`, `server`, `aiohttp`) where appropriate so unit tests and headless imports never fail on missing optional runtime modules.
5. **First-Class Video Support:** Support ComfyUI's native `VIDEO` type, **VideoHelperSuite (`VHS_FILENAMES`)**, and direct disk paths. Automatically route files ≤ 100 MB to `client.media.upload(...)` and MP4/MOV > 100 MB to `client.media.upload_multipart(...)`.
6. **Idempotency & Smart Caching:**
   - Derive deterministic `Idempotency-Key` values (or accept an explicit key) when calling `client.posts.create(...)` so transient 5xx retries never double-post.
   - Implement content-based `IS_CHANGED` on upload nodes (hashing tensor/file content + encoding options + `force_reupload`) so unchanged renders don't re-upload needlessly.
7. **n8n-Level UX in ComfyUI:** Ship a lightweight `web/js/bulkit.js` extension + `bulkit_comfy/server_routes.py` endpoints for ComfyUI Settings API key storage, a live connected-channel picker (with `needsReconnect` warnings), and clean UI feedback.
8. **Comfy Registry Ready:** Valid `pyproject.toml` with `[project]` and `[tool.comfy]`, `.comfyignore`, `requirements.txt`, CI workflow (lint + typecheck + pytest), and `Comfy-Org/publish-node-action@v1` release workflow.

---

## 2. Repository Structure & Ownership Split

```text
ComfyUI-Bulkit/
├── __init__.py                        # [Claude] Exports NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, WEB_DIRECTORY, registers routes safely
├── PLAN.md                            # [Orchestrator] Shared specification & contracts
├── README.md                          # [Codex] Full documentation, install, security, node reference, examples
├── LICENSE                            # [Orchestrator] MIT
├── .gitignore                         # [Orchestrator]
├── .comfyignore                       # [Claude] Exclude tests/dev artifacts from Registry bundle
├── pyproject.toml                     # [Claude] Packaging, ruff/mypy/pyright/pytest config, [tool.comfy]
├── requirements.txt                   # [Claude] Runtime deps for legacy ComfyUI Manager installs
├── bulkit_comfy/
│   ├── __init__.py                    # [Claude] Package metadata & version
│   ├── auth.py                        # [Claude] Credential resolution, masking, 0o600 local store
│   ├── client.py                      # [Claude] Bulkit SDK wrapper, error formatting, idempotency helpers
│   ├── media.py                       # [Claude] IMAGE tensor encoding (≤10 MB), VIDEO/VHS/path extraction & upload routing
│   ├── nodes.py                       # [Claude] All 6 ComfyUI node classes + mappings
│   └── server_routes.py               # [Codex] PromptServer aiohttp endpoints under /bulkit/*
├── web/
│   └── js/
│       └── bulkit.js                  # [Codex] ComfyUI Settings panel, live channel picker, status notifications
├── examples/
│   ├── flux_image_to_social_draft.json     # [Codex] Single image -> BulkitCreatePost
│   ├── batch_carousel_schedule.json        # [Codex] Batch images -> BulkitUploadImage -> BulkitCreatePost
│   └── video_vhs_to_reels_draft.json       # [Codex] VHS video -> BulkitUploadVideo -> BulkitCreatePost -> BulkitGetPostStatus
├── tests/
│   ├── conftest.py                    # [Claude] Shared fixtures (isolated config dir, mock SDK clients)
│   ├── test_auth.py                   # [Claude]
│   ├── test_media.py                  # [Claude]
│   ├── test_nodes.py                  # [Claude]
│   └── test_server_routes.py          # [Codex]
└── .github/
    └── workflows/
        ├── ci.yml                     # [Claude] ruff, pyright/mypy, pytest across Python 3.10–3.12
        └── publish.yml                # [Claude] Comfy-Org/publish-node-action@v1 on main version bump
```

---

## 3. Shared Interface Contracts (Must Match Exactly)

### 3.1 `bulkit_comfy.auth` (Implemented by Claude, Consumed by Codex)

```python
@dataclass(frozen=True)
class ResolvedCredentials:
    api_key: str
    base_url: str | None
    source: Literal["explicit", "env", "file"]
    is_test_mode: bool

def get_credentials_path() -> Path: ...
def mask_api_key(api_key: str) -> str: ...
def is_test_api_key(api_key: str) -> bool: ...
def resolve_credentials(
    api_key: str | None = None,
    base_url: str | None = None,
) -> ResolvedCredentials: ...  # Raises ValueError with clear instructions if none found
def save_credentials(api_key: str, base_url: str | None = None) -> Path: ...
def clear_credentials() -> bool: ...
def get_credential_status() -> dict[str, Any]:
    # Returns:
    # {
    #   "configured": bool,
    #   "source": "env" | "file" | None,
    #   "masked_key": str | None,
    #   "is_test_mode": bool,
    #   "base_url": str | None,
    # }
```

### 3.2 `bulkit_comfy.client` (Implemented by Claude, Consumed by Codex)

```python
@dataclass(frozen=True)
class BulkitClientConfig:
    api_key: str
    base_url: str | None = None
    source: Literal["explicit", "env", "file"] = "env"
    is_test_mode: bool = False

def build_client(
    config: BulkitClientConfig | None = None,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> Bulkit: ...

def format_bulkit_error(exc: Exception) -> str: ...
def derive_idempotency_key(prefix: str, payload: Any) -> str: ...
```

### 3.3 ComfyUI Nodes (Implemented by Claude, Referenced by Codex in `web/js/bulkit.js` and `examples/*.json`)

All nodes use `CATEGORY = "Bulkit"`.

| Node Class Key (`NODE_CLASS_MAPPINGS`) | Display Name | Output Node? | Inputs (Required / Optional) | Outputs (`RETURN_TYPES` / `RETURN_NAMES`) |
| --- | --- | --- | --- | --- |
| `BulkitClient` | `Bulkit Client` | No | Opt: `api_key` (STRING), `base_url` (STRING) | `("BULKIT_CLIENT",)` / `("client",)` |
| `BulkitListChannels` | `Bulkit List Channels` | No | Req: `platform_filter` (combo: `all` + 12 platform IDs), `exclude_needs_reconnect` (BOOLEAN, default True); Opt: `client` (BULKIT_CLIENT) | `("STRING", "STRING")` / `("channel_ids", "channels_json")` |
| `BulkitUploadImage` | `Bulkit Upload Image` | No | Req: `images` (IMAGE), `format` (`["PNG", "JPEG", "WEBP"]`), `quality` (INT 1–100, default 92), `filename_prefix` (STRING, default `"comfyui"`), `enabled` (BOOLEAN, default True); Opt: `client` (BULKIT_CLIENT), `alt_text` (STRING), `existing_media_ids` (BULKIT_MEDIA_IDS), `force_reupload` (BOOLEAN, default False) | `("BULKIT_MEDIA_IDS", "STRING", "IMAGE")` / `("media_ids", "media_ids_json", "images")` |
| `BulkitUploadVideo` | `Bulkit Upload Video` | No | Req: `enabled` (BOOLEAN, default True); Opt: `client` (BULKIT_CLIENT), `video` (VIDEO), `vhs_filenames` (VHS_FILENAMES), `file_path` (STRING), `alt_text` (STRING), `existing_media_ids` (BULKIT_MEDIA_IDS), `force_reupload` (BOOLEAN, default False) | `("BULKIT_MEDIA_IDS", "STRING")` / `("media_ids", "media_ids_json")` |
| `BulkitCreatePost` | `Bulkit Create Post` | **Yes** | Req: `channel_ids` (STRING), `content` (STRING multiline), `intent` (`["draft", "schedule", "now"]`, default `"draft"`), `enabled` (BOOLEAN, default True); Opt: `client` (BULKIT_CLIENT), `media_ids` (BULKIT_MEDIA_IDS), `images` (IMAGE), `video` (VIDEO), `vhs_filenames` (VHS_FILENAMES), `scheduled_at` (STRING), `title` (STRING), `post_type` (STRING), `platform_options_json` (STRING multiline), `tag_ids` (STRING), `image_format` (`["PNG", "JPEG", "WEBP"]`), `idempotency_key` (STRING) | `("STRING", "STRING", "STRING")` / `("post_id", "status", "response_json")` + `ui` dict with `bulkit_post` summary |
| `BulkitGetPostStatus` | `Bulkit Get Post Status` | **Yes** | Req: `post_id` (STRING), `wait_until_terminal` (BOOLEAN, default False), `timeout_seconds` (INT 5–600, default 60), `poll_interval_seconds` (FLOAT 1.0–30.0, default 3.0); Opt: `client` (BULKIT_CLIENT) | `("STRING", "STRING", "STRING")` / `("status", "remote_urls_json", "response_json")` + `ui` dict with `bulkit_status` summary |

#### Custom ComfyUI Types
- `BULKIT_CLIENT`: `BulkitClientConfig` instance (never exposes raw key in `__repr__`)
- `BULKIT_MEDIA_IDS`: `list[dict[str, Any]]` (each entry `{"id": str, "alt_text": str | None, "file_name": str, "mime_type": str}` so alt text travels cleanly from upload nodes into `BulkitCreatePost`'s `media_alt_text` map!)

#### Important `BulkitCreatePost` Rules
- Supports comma-separated or newline-separated `channel_ids`.
- When `enabled=False`, performs **zero network calls** and returns `("", "skipped", '{"skipped": true}')`.
- When `intent == "schedule"`, validates `scheduled_at` is non-empty before calling API.
- If `images`, `video`, or `vhs_filenames` are directly attached alongside or instead of `media_ids`, uploads them first and combines all media IDs in order.
- Builds `channels` payload matching `bulkit-python`'s `CreatePostChannelParam`:
  `{"channel_id": cid, "blocks": [{"content": content, "media_ids": [...], "media_alt_text": {...}}], ...}` (adding `title`, `post_type`, `options` only when non-empty).
- Supports per-channel partial scheduling failures gracefully: surfaces each channel's status & error in `response_json` and `ui`.
- Sends `idempotency_key` (explicit or deterministically derived) to `client.posts.create(...)`.

### 3.4 Server Routes Contract (`bulkit_comfy/server_routes.py`, Implemented by Codex)

- Function: `register_routes(prompt_server: Any | None = None) -> bool`
  - Called by root `__init__.py` inside a `try/except ImportError` guard so non-ComfyUI environments still import cleanly.
- Routes (all JSON, never return raw API key):
  - `GET /bulkit/status` → `get_credential_status()`
  - `POST /bulkit/credentials` → accepts `{"api_key": str, "base_url"?: str, "verify"?: bool}` → if `verify=True`, verifies via `client.channels.list()` before saving → calls `save_credentials(...)` → returns masked status.
  - `DELETE /bulkit/credentials` → calls `clear_credentials()` → returns updated status.
  - `GET /bulkit/channels` → returns `{"channels": [...], "is_test_mode": bool, "cached": bool}` (30s TTL cache, `?refresh=1` forces refresh, cache cleared on credential change).
  - `GET /bulkit/channels/{channel_id}/capabilities` → returns channel capabilities JSON.
  - `GET /bulkit/tags` → returns `{"tags": [...]}`.

### 3.5 Frontend Extension (`web/js/bulkit.js`, Implemented by Codex)

- Uses standard ComfyUI imports (`../../scripts/app.js`, `../../scripts/api.js`).
- Registers ComfyUI Settings under category `Bulkit`:
  - `Bulkit.ApiKey` (password/masked input or action button that calls `POST /bulkit/credentials` and does **not** persist the raw key in ComfyUI's frontend `comfy.settings.json` — only triggers backend save to `0o600` file, then clears the input!)
  - `Bulkit.BaseUrl` (optional custom API base URL)
- Enhances `BulkitCreatePost` nodes on creation:
  - Adds a `"Pick Channels..."` button widget that fetches `/bulkit/channels`, opens a lightweight modal/picker showing connected accounts (`platform`, `name`, `@username`, `needsReconnect` warning badge, `TEST MODE` badge when using `bk_test_...`), lets the user check one or more channels, and writes their IDs into the `channel_ids` widget.
  - Listens for `onExecuted` to show a concise toast/status widget with the created post ID, intent/status, and any per-channel warnings.

---

## 4. Verification Plan

1. **Static analysis:** `ruff check .`, `ruff format --check .`, `pyright` / `mypy`.
2. **Unit & contract tests (`pytest`):**
   - `test_auth.py`: priority order (explicit > env > file), `0o600` permissions, masking, `bk_test_` detection, clear/missing errors.
   - `test_media.py`: `[B, H, W, C]` batch tensor encoding (PNG/JPEG/WEBP), >10 MB rejection/warning, native `VIDEO` mock, `VHS_FILENAMES` tuple extraction, file-size threshold routing (`<= 100 MB` → `upload`, `> 100 MB` → `upload_multipart`).
   - `test_nodes.py`: all 6 nodes, `enabled=False` no-op, default `intent="draft"`, `schedule` validation, carousel chaining via `existing_media_ids`, alt text propagation, `Idempotency-Key` generation, polling terminal states in `BulkitGetPostStatus`, formatted `BulkitError` messages, no raw key in `repr(client_config)`.
   - `test_server_routes.py`: all `/bulkit/*` routes, cache TTL + refresh + invalidation on credential update, verify-before-save error handling, raw API key never echoed in any response.
3. **Example workflow validation:** Parse all `examples/*.json` and verify every Bulkit node type & widget count/order matches `NODE_CLASS_MAPPINGS`.
4. **Import smoke test:** Import root `__init__.py` cleanly in a fresh Python process without ComfyUI installed, verify `NODE_CLASS_MAPPINGS`, `NODE_DISPLAY_NAME_MAPPINGS`, and `WEB_DIRECTORY`.

---

## 5. Registry & Ecosystem Release Checklist (Post-Build)

- [ ] Create GitHub repo `bulkit-io/ComfyUI-Bulkit` and push `main`
- [ ] Claim Publisher ID (`bulkit`) on `registry.comfy.org` and store `REGISTRY_ACCESS_TOKEN` in GitHub Secrets
- [ ] Verify 1-click install via `comfy node install bulkit` and ComfyUI Manager
- [ ] Add ComfyUI guide to `../bulkit-docs`, `/comfyui` page to `../bulkit-landing`, and row to `bulkit-app/AGENTS.md`
