# API reference

Public symbols are re-exported from `ianuacare` (`from ianuacare import ...`).

## Domain models

Module path: `ianuacare.core.models`

### `User`

- `user_id: str`
- `role: str`
- `permissions: list[str]`

### `RequestContext`

- `user: User`
- `product: str`
- `metadata: dict` — use for **non-PHI** routing keys (e.g. `model_key`).

### `LoginTokens`

Module path: `ianuacare.core.models.login_tokens`

- `access_token: str`, `id_token: str`, `refresh_token: str`
- `token_type: str` (default `"Bearer"`)
- `expires_in: int | None` — seconds, when provided by the IdP

### `RegistrationResult`

Module path: `ianuacare.core.models.registration_result`

- `user_sub: str` — Cognito `UserSub`.
- `user_confirmed: bool` — `True` if no further confirmation step is required for the user pool policy.

### `PasswordResetDelivery`

Module path: `ianuacare.core.models.password_reset_delivery`

- `destination: str` — masked destination from Cognito (`CodeDeliveryDetails`).
- `delivery_medium: str` — e.g. `EMAIL`, `SMS`.

### `DataPacket`

Mutable pipeline state:

- `raw_data`, `parsed_data`, `validated_data`, `processed_data`, `inference_result`
- `metadata: dict` — includes `request_id`, `product`, `user_id` after `DataManager.collect()`.

## Exceptions (`IanuacareError`)

Module path: `ianuacare.core.exceptions`

- `IanuacareError` — base; has `message` and `code`.
- `AuthenticationError`, `AuthorizationError`, `ValidationError`, `OrchestrationError`, `InferenceError`, `StorageError`.

## Auth

Module path: `ianuacare.core.auth`

### `UserRepository`

- `get_user_by_token(token: str) -> dict` — raises `KeyError` if unknown.
- `register_token(token, user_dict)` — convenience for tests.

### `AuthService`

- `authenticate(token: str) -> User` — raises `AuthenticationError`.
- `authorize(user: User, required_permission: str) -> None` — raises `AuthorizationError`.
- `build_context(user, *, product, metadata=...)` — builds `RequestContext`.

### `CognitoLoginService`

Module path: `ianuacare.core.auth.cognito_login` — also re-exported from `ianuacare`.

Requires optional dependency **`pip install "ianuacare[aws]"`** (or `boto3`).

- Constructor: `CognitoLoginService(region, app_client_id, *, client_secret=None)`
  - Pass `client_secret` when the Cognito app client is **confidential** (computes `SECRET_HASH` for `USER_PASSWORD_AUTH`).
- `login(username: str, password: str) -> LoginTokens` — calls Cognito `InitiateAuth` with `USER_PASSWORD_AUTH`.
  - On invalid credentials: `AuthenticationError` with `code="invalid_credentials"`.
  - On throttling: `code="rate_limited"`.
  - If Cognito returns a **challenge** (e.g. `NEW_PASSWORD_REQUIRED`, MFA): `code="cognito_challenge"` — handle `RespondToAuthChallenge` in the application layer if needed.
  - Other Cognito client errors: `code="cognito_error"`.

Typical flow: `login()` → use `LoginTokens.access_token` with `AuthService` + `CognitoUserRepository`.

### `CognitoRegistrationService`

Module path: `ianuacare.core.auth.cognito_registration` — also re-exported from `ianuacare`.

Requires **`[aws]`** (`boto3`). The user pool must allow **self-registration** on the app client.

- Constructor: `CognitoRegistrationService(region, app_client_id, *, client_secret=None)`.
- `register(username, password, *, attributes=None) -> RegistrationResult` — Cognito `SignUp`.
  - `attributes`: optional `dict` of Cognito attribute names to values (e.g. `email`, `phone_number`).
  - Failures: mostly `ValidationError` (`username_exists`, `invalid_password`, `invalid_parameter`, `user_lambda_validation`, `cognito_error`); throttling uses `AuthenticationError` with `code="rate_limited"`.
- `confirm(username, confirmation_code) -> None` — Cognito `ConfirmSignUp` after email/SMS code.
  - Failures: `ValidationError` (`invalid_confirmation_code`, `expired_confirmation_code`, `confirm_not_allowed`, `user_not_found`, `alias_exists`, …); rate limit as above.

After `user_confirmed` is true (or after `confirm()`), the user can call `CognitoLoginService.login()`.

### `CognitoAccountService`

Module path: `ianuacare.core.auth.cognito_account` — also re-exported from `ianuacare`.

Requires **`[aws]`** (`boto3`).

- Constructor: `CognitoAccountService(region, app_client_id, *, client_secret=None)`.
- `request_password_reset(username) -> PasswordResetDelivery` — `ForgotPassword` (user receives a code).
- `confirm_password_reset(username, confirmation_code, new_password) -> None` — `ConfirmForgotPassword`.
- `logout(access_token) -> None` — `GlobalSignOut` (invalidates **refresh** tokens for the user; access token may still work until expiry — discard it client-side).
- `change_password(access_token, previous_password, new_password) -> None` — `ChangePassword` for a signed-in user.
- `update_profile_attributes(access_token, attributes: dict[str, str]) -> None` — `UpdateUserAttributes` (standard and custom attribute names as Cognito expects).

Errors combine `ValidationError` and `AuthenticationError` (e.g. `invalid_token`, `invalid_credentials`, `rate_limited`, `invalid_password`, `alias_exists`, `limit_exceeded`, `password_reset_required`). See Cognito docs for pool-specific behavior.

## Infrastructure: Cognito (`ianuacare.infrastructure.auth`)

Module path: `ianuacare.infrastructure.auth`

Requires **`[aws]`** (`boto3`; token validation also needs `python-jose`).

### `CognitoUserRepository`

- Constructor: `CognitoUserRepository(region, user_pool_id, app_client_id)` (pool/client ids are stored for alignment with your config; `get_user` uses the access token).
- `get_user_by_token(token: str) -> dict` — `get_user` + JWT claims for `role` / `permissions` custom attributes.

### `CognitoPasswordAuthenticator`

Lower-level adapter used by `CognitoLoginService`:

- `initiate_user_password_auth(username, password) -> dict` — raw `initiate_auth` response; maps `ClientError` to `AuthenticationError` as above.

### `CognitoRegistrationClient`

Lower-level adapter used by `CognitoRegistrationService`:

- `sign_up(username, password, *, attributes=None) -> dict` — boto3 `sign_up` response.
- `confirm_sign_up(username, confirmation_code) -> None` — wraps `confirm_sign_up`.
- Maps `ClientError` to `ValidationError` / `AuthenticationError` (rate limits) as documented for `CognitoRegistrationService`.

### `CognitoAccountClient`

Lower-level adapter used by `CognitoAccountService`:

- `forgot_password`, `confirm_forgot_password`, `global_sign_out`, `change_password`, `update_user_attributes`.

## Pipeline

Module path: `ianuacare.core.pipeline`

### `DataManager`

- `collect(input_data, context: RequestContext) -> DataPacket`

### `DataValidator`

- `validate(packet: DataPacket) -> DataPacket` — sets `validated_data`; raises `ValidationError` if `raw_data` is missing (unless `allow_none_raw=True`).
- `validate_bucket_payload(value, *, content_type, operation)` — for bucket flows (`audio` / `text`): `prepare_upload`, `upload_direct`, `retrieve`, `retrieve_to_local`.

### `Pipeline`

Compatibility facade composing `PipelineModel` (inference) and `PipelineDatabase` (storage). Both can be accessed directly via `pipeline.model` and `pipeline.database`, or constructed standalone.

- Constructor: `data_manager`, `validator`, `writer`, `reader`, `orchestrator`, `audit_service`. Optional keyword-only `storage_input_parser`, `storage_output_parser` for custom storage parsers.
- `model -> PipelineModel`, `database -> PipelineDatabase`.
- `run(input_data, context) -> DataPacket` — backward-compatible alias of `run_model`.
- `run_model(...)` / `run_crud(...)` / `run_vector(...)` / `run_bucket(...)` — delegate to `PipelineModel` or `PipelineDatabase`.
- `run_audio(operation, input_data, context)` — convenience alias for `run_bucket(..., content_type="audio")` (use `stack.pipeline.database.run_bucket` if you call `PipelineDatabase` directly without the facade).

### `PipelineModel`

- Constructor: `data_manager`, `validator`, `writer`, `orchestrator`, `audit_service`.
- `run_model(input_data, context: RequestContext) -> DataPacket` — full inference flow (`collect -> validate -> write_raw -> orchestrate -> write_processed -> write_result`). Persists raw, processed and result artifacts (DB + S3).

### `PipelineDatabase`

- Constructor: `data_manager`, `validator`, `writer`, `reader`, `audit_service`. Keyword-only: `input_parser: StorageInputParser | None`, `output_parser: StorageOutputParser | None`, `embed_text_fn: Callable[[str, RequestContext], list[float]] | None` (required for vector `search` with `prompt`).
- `run_crud(operation, input_data, context) -> DataPacket` — CRUD flow:
  - write ops (`create`, `update`, `delete`) use `Writer`
  - read ops (`read_one`, `read_many`) use `Reader`
  - result is set in `packet.processed_data` consistently.
- `run_vector(operation, input_data, context) -> DataPacket` — vector flow:
  - write ops: `upsert` / `delete` use `Writer`
  - read ops: `search` and `scroll` use `Reader`
  - `search` supports `vector` (precomputed) or `prompt` (embedded on-the-fly via the injected `embed_text_fn`, defaulted to `Orchestrator.embed_text` by `create_stack`)
  - `upsert`: `vector_field` is required (`text`, `chunks`, `sentence`, `words`); `text` stores one point per artefact, the other levels store one point per list element
  - `search`: `filters.level` is required (`text`, `chunks`, `sentence`, `words`)
  - `scroll`: lists all points in the collection (paginated internally); optional `filters` for exact-match payload fields; with `QdrantDatabaseClient`, uses the official client's `scroll` API until all pages are consumed
- `run_bucket(operation, input_data, context, *, content_type: "audio" | "text", bucket_name: str | None = None) -> DataPacket` — object storage + DB metadata for **audio** (`.wav` / `.mp3`) or **text** (`.txt` / `.md`). Operations: `prepare_upload`, `upload_direct`, `retrieve`, `retrieve_to_local`. Audit events: `pipeline_bucket_started` / `pipeline_bucket_completed` (with `content_type` in details). If `bucket_name` is set, it is stored on `packet.metadata["bucket_name"]` for custom routing.

### `StorageInputParser` / `StorageOutputParser`

Hooks invoked by `PipelineDatabase` around storage I/O, distinct from the model-side `InputDataParser` / `OutputDataParser`:

- `StorageInputParser.prepare_for_persist(packet, *, channel, operation, context)` — called before write ops on `crud`, `vector`, and `bucket` channels (bucket replaces the legacy `audio`-only channel for `run_bucket`).
- `StorageOutputParser.after_read(packet, *, channel, operation, context)` — called after read ops; `packet.processed_data` carries the read result.
- `PassthroughStorageInputParser` / `PassthroughStorageOutputParser` — default no-op implementations.

### Storage `Writer` / `Reader` (bucket)

- `Writer.write_bucket_upload_reference(..., content_type: "audio" | "text")` — metadata + presigned upload URL; object keys use a `.../audio/...` or `.../text/...` segment. `Writer.write_audio_*` delegates with `content_type="audio"`.
- `Writer.write_bucket_direct_upload(..., content_type=...)` — upload bytes then persist metadata.
- `Reader.read_bucket(...)` — read one record and attach `download_url` when the bucket supports presigned GET. `Reader.read_audio` delegates to `read_bucket`.

### `InMemoryBucketClient`

- Provides stub `generate_presigned_upload_url` / `generate_presigned_download_url` so `prepare_upload` / `retrieve` flows work in tests without S3.

## Orchestration

Module path: `ianuacare.core.orchestration`

### `InputDataParser`

- `parse(packet: DataPacket, *, model_key: str | None = None) -> DataPacket` — sets `parsed_data` from `validated_data`; when `model_key` is set, the default implementation maps inputs to the provider payload (for example `llm` → `{"prompt": "", "text": ...}`, `diarization` → `segments` plus optional `audio_path`, `num_speakers`, `language`, `response_format`). Override `_parse_impl(validated, *, model_key)` for custom parsing.

### `OutputDataParser`

- `parse(packet: DataPacket, *, model_key: str | None = None, schema: Mapping | None = None) -> DataPacket` — reads `inference_result`, runs model-specific post-processing (branching by `model_key`), and writes the normalized value to `processed_data`.
- Branch `llm`: when `schema` is provided, validates required fields (`schema["required"]`) and top-level property types (`schema["properties"][name]["type"]`, supporting `object`, `array`, `string`, `integer`, `number`, `boolean`, `null`, and list-of-types for unions). When `schema is None`, only normalization is applied.
- Branch `diarization`: only normalization (hook available for future post-processing).
- Branch `text_embedder`: wraps output as `{"artefatti": [ ... ]}`.
- Default branch: only normalization.
- Normalization: `dict` results are copied; non-dict results are wrapped as `{"output": result}`.

### `Orchestrator`

- `execute(packet, context) -> DataPacket` — select model, parse input with `model_key`, run inference, then parse output (with optional JSON schema read from `context.metadata["output_schema"]`) and set `processed_data` and `inference_result`.
- `_select_model(context, packet) -> str` — uses `context.metadata["model_key"]`, `packet.metadata["model_key"]`, `default_model_key`, or a single registered model.
- Constructor takes `input_parser: InputDataParser` and `output_parser: OutputDataParser` (separate stages around the model).
- Optional cache integration via `cache: CacheClient | None` and `cache_ttl_seconds`; the output parser runs on both cache-hit and cache-miss paths so `processed_data` is always coherent with the schema.
- `embed_text(text, context) -> list[float]` — helper used by vector search to produce a query vector through the registered `text_embedder` model.

## AI

Module paths: `ianuacare.ai`, `ianuacare.ai.models`, `ianuacare.ai.providers`, `ianuacare.ai.parsers`

### Inference models (`ianuacare.ai.models.inference`)

- `BaseAIModel.run(payload: Any) -> Any` — abstract entry point.
- `NLPModel(provider, model_name)` — base NLP model delegating to provider.
- `Transcription.run(payload) -> dict` — `infer(...)` + `ModelOutNormalizer.normalize_transcript`.
- `AudioEmotionModel(provider, model_name, normalizer, *, min_clip_seconds=1.0, max_clip_seconds=300.0, merge_consecutive=False)` — single-clip ADV or duration-weighted batch for `segments` + `speaker_id`. See [Audio emotion](audio-emotion.md).
- `LLMModel(provider, model_name, normalizer, *, temperature=0.7, top_p=1.0, top_k=None, max_tokens=None, stop=None, seed=None, frequency_penalty=None, presence_penalty=None, repetition_penalty=None, reasoning_effort=None, reasoning_enabled=None, response_format=None, extra=None, additional_model_fields=None)` — construction-time generation parameters; only non-`None` values are forwarded as `params` to the provider. Set `temperature=None` / `top_p=None` to omit built-in defaults. Property `params` returns a read-only copy. See [LLM generation parameters](llm-generation-params.md).
- `LLMModel.run(payload) -> dict` — `infer(..., params=self._params)` + `ModelOutNormalizer.normalize_summary`.
- `LLMModel.stream(payload) -> Iterator[str]` — text fragments from `AIProvider.infer_stream(..., params=self._params)`.
- `LLMModel.arun(payload) -> dict` — async via `AIProvider.ainfer(..., params=self._params)` + `normalize_summary`.
- `LLMModel.astream(payload) -> AsyncIterator[str]` — chunks from `AIProvider.ainfer_stream(..., params=self._params)`.
- `LLMModel.finalize_stream_text(text) -> dict` — normalizes assembled stream text like `run`.
- `TextEmbedder.run(payload) -> dict` — returns text/sentence/word vectors in a normalized artefact shape. Every vector in the provider batch must share one dimension; a mismatch raises `InferenceError` (the document mean no longer keeps only the first vector's length).
- `SpeakerEmbedder.run(payload) -> list[float] | list[list[float]]` — MFCC-based embedding per segment (batch via `segments` key); requires `audio_path`; uses librosa only.
- `CamPlusPlusEmbedder.run(payload) -> list[float] | list[list[float]]` — CAM++ ONNX speaker embedding per segment (batch via `segments` key); requires `audio_path` and `onnxruntime`; default embedder for `DiarizationModel`. `clear_cache()` drops the cached waveform (called by `DiarizationModel.run` at the end of every run).
- `SpeakerClusterer(num_speakers=2, random_state=42).run(payload) -> list[int]` — K-Means on L2-normalized vectors; `payload["num_speakers"]` overrides the constructor default when valid.
- `DiarizationModel.run(payload) -> dict` — composes transcription, parsers, embedder, clusterer. Payload fields: `num_speakers` (default `2`), `min_embedding_seconds` (default `1.0`), `merge_transcript_gaps` (default `false`), `max_segment_seconds` (default `30`), `use_spectral_split` (default `true`), `spectral_threshold` (default `0.35`), `spectral_hop_seconds` (default `2.0`), `spectral_min_gap_seconds` (default `1.5`). Returns `raw_transcription`, `segments`, and `speakers` (`id`, `label`, `segment_count`).
- `LabelClusterer.run(payload) -> dict` — generic label mapping clusterer. Expects `vectors` and `label_clusters` in payload (optional aligned `texts` and `point_ids` per vector row), clusters vectors in original space, maps each cluster to the nearest label prototype (built via `TextEmbedder`), and returns `labels`, `assigned_labels`, `cluster_to_label`, t-SNE visualization fields (`projected_vectors`, `explained_variance_ratio` — always `[]`, kept for output-shape compatibility since t-SNE has no explained-variance concept), plus echoed `texts` and `point_ids` (defaults: empty strings and `null` ids when omitted).
- `RankedLabelClusterer.run(payload) -> dict` — generic label mapping clusterer with ranked output. Expects `vectors`, `label_clusters`, optional aligned `texts`, optional `point_ids`, and optional `num_clusters`; returns `labels`, `assigned_labels`, `cluster_to_label`, `ranked_clusters` sorted by numerosity (`count`, `percentage`, `examples` up to 5, optional `keywords`), plus echoed `texts` and `point_ids` (defaults: empty strings and `null` ids when omitted).

### Normalizer (`ianuacare.ai.models.normalizer`)

- `ModelOutNormalizer.normalize_transcript(raw) -> dict`
- `ModelOutNormalizer.normalize_audio_emotion(raw) -> dict[str, float]` — arousal, dominance, valence.
- `ModelOutNormalizer.normalize_summary(raw) -> dict`
- `ModelOutNormalizer.normalize_task(raw) -> dict`

### Providers (`ianuacare.ai.providers`)

- `AIProvider.infer(model_name, payload, *, model_type=None, params=None) -> Any` — provider contract (raw output). `params` is an optional generic generation mapping (for example `temperature`, `top_p`, `reasoning_effort`, `response_format`); each provider maps supported keys to its backend.
- `AIProvider.infer_stream(model_name, payload, *, model_type=None, params=None) -> Iterator[str]` — optional streaming; default yields one chunk from `infer`.
- `AIProvider.ainfer(model_name, payload, *, model_type=None, params=None)` — async; default runs `infer` in a worker thread.
- `AIProvider.ainfer_stream(model_name, payload, *, model_type=None, params=None) -> AsyncIterator[str]` — async stream; default materializes `infer_stream` in a thread.
- `CallableProvider` — callable-backed provider for tests (`params` accepted, ignored).
- `InferenceGatewayProvider(base_url, *, api_key=None, timeout_seconds=600.0, batch_size=32, tool_models=(), post_fn=None)` - gateway HTTP client. `infer` normalizes completed results; `submit` returns an envelope; `get_job` and `get_result` consult durable async jobs. `tool_models` explicitly enables agent tools per alias. Also exposes `asubmit`, `aget_job`, `aget_result`. See [Inference gateway](inference-gateway.md).
- `GatewayJobPending` - `InferenceError` carrying `.job`, `.job_id`, `.model_name` and `.status`; the job was already submitted.
- `GatewayHTTPError` - `InferenceError` exposing HTTP `status_code`, gateway `.code` and `retry_after`.
- `TogetherAIProvider(api_key, default_model, *, default_params=None)` — Together chat completions adapter; merges `default_params` with per-call `params` (per-call wins). Maps `reasoning_enabled` → `reasoning={"enabled": ...}` and spreads `extra`. Embeddings ignore `params`.
- `SpeechTranscriptionProvider` — file-based ASR adapter (`params` accepted, ignored). Files above 25 MB are split into mono PCM_16 WAV chunks (at most 24 MB and 1200 s each) streamed from disk: WAV/WAVEX/FLAC/AIFF directly with libsndfile, every other format after an `ffmpeg` transcode to 16 kHz mono (`ffmpeg_timeout_seconds`, default `900`); segment and word times are shifted by each chunk offset.
- `RestHostedModelProvider` — POST to a hosted REST endpoint via injectable `build_request` / `parse_response` / `post_fn`; merges `params` into dict payloads before `build_request`.
- `RestRequest` — dataclass (`url`, `headers`, `body`, `method`) returned by `build_request`.
- `SelfHostedEmbeddingProvider(endpoint_url, *, api_key=None, input_type="document", instruction=None, dimensions=None, batch_size=32, timeout_seconds=600.0, post_fn=None)` — self-hosted text embedding adapter; sends `{"model": model_name, "payload": {"texts": [...]}}` and returns the `embeddings` list. Splits the batch into `batch_size` requests preserving order, and merges constructor defaults with per-call `params` (per-call wins). Drop-in provider for `TextEmbedder`.

### Parsers (`ianuacare.ai.parsers`)

- `BaseParser.parse(data) -> Any`
- `PauseParser.parse(segments, merge_gaps=None) -> list[dict]` — optional gap merge (default enabled on the parser instance; diarization defaults to no merge).
- `SpectralParser.parse(segment) -> dict[str, float]`
- `spectral_segmenter.detect_spectral_boundaries(audio_path, *, hop_seconds, threshold, min_gap_seconds) -> list[float]` — MFCC-based change-point detector; returns sorted boundary timestamps.
- `segment_duration.split_by_spectral_boundaries(segments, boundaries) -> list[dict]` — split ASR segments at pre-computed spectral boundaries.
- `segment_duration.split_by_max_duration(segments, *, max_duration_seconds) -> list[dict]` — uniform time-based splitting fallback.

## Breaking migration notes

- `SummaryModel` was renamed to `LLMModel` (`ianuacare.ai.models.inference.LLM`). Update imports and `model_key` values (for example `"llm"` when using the default `InputDataParser` mapping).
- The single `DataParser` was split into `InputDataParser` (ex-`DataParser`) and `OutputDataParser`. `Orchestrator(parser=...)` is replaced by `Orchestrator(input_parser=..., output_parser=...)`; the old `DataParser` is no longer exported.
- Removed modules: `ianuacare.ai.base`, `ianuacare.ai.provider`, `ianuacare.ai.nlp`, `ianuacare.ai.audio`, `ianuacare.ai.cv`, `ianuacare.ai.tabular`.
- Use `CallableProvider` instead of instantiating `AIProvider` directly.
- Model outputs are normalized dictionaries stored in `DataPacket.inference_result`.

## Storage

Module path: `ianuacare.infrastructure.storage`

### Protocols

- `DatabaseClient`:
  - `create(collection, record) -> dict`
  - `read_one(collection, *, key, value) -> dict | None`
  - `read_many(collection, *, filters=None) -> list[dict]`
  - `update(collection, *, key, value, updates) -> dict`
  - `delete(collection, *, key, value) -> dict`
  - legacy compatibility: `write(...)`, `fetch_all(...)`
- `BucketClient`: `upload(key, content) -> dict`, `download(key) -> Any`
- `VectorDatabaseClient`:
  - `ensure_collection(name, *, vector_size, distance="Cosine") -> dict`
  - `upsert(collection, points) -> dict`
  - `search(collection, *, vector, top_k=10, filters=None, score_threshold=None) -> list[dict]`
  - `delete(collection, *, ids=None, filters=None) -> dict`
  - `scroll(collection, *, filters=None, batch_size=256, with_vectors=False, with_payload=True) -> list[dict]` — each row includes `id`; payload/vector presence matches the flags (`QdrantDatabaseClient` wraps `QdrantClient.scroll` in a loop)

### Implementations

- `InMemoryDatabaseClient`, `InMemoryBucketClient`, `InMemoryVectorDatabaseClient`
- `PostgresDatabaseClient` (optional dependency: `psycopg`) using relational columns with safe identifiers (`psycopg.sql`)
- `S3BucketClient` (optional dependency: `boto3`)
- `QdrantDatabaseClient` (optional dependency: `qdrant-client`)

### `Writer`

- `write_raw(packet, context) -> dict`
- `write_processed(packet, context) -> dict`
- `write_result(packet, context) -> dict`
- `write_log(message, context) -> dict` — **message must not contain PHI**.
- CRUD write methods:
  - `write_create(collection, payload, context) -> dict`
  - `write_update(collection, *, lookup_field, lookup_value, updates, context) -> dict`
  - `write_delete(collection, *, lookup_field, lookup_value, context) -> dict`
- Optional `encryption: EncryptionService | None` at constructor time.
- Optional `vector_client: VectorDatabaseClient | None` at constructor time.
- Vector write methods:
  - `write_vector_upsert(collection, artefatti, *, vector_field, context) -> dict`
    - `vector_field`: `text`, `chunks`, `sentence`, or `words` (maps to `{level}` / `{level}_vect` keys on each artefact)
  - `write_vector_delete(collection, *, ids=None, filters=None, context) -> dict`

Raises `StorageError` on failure.

### `Reader`

- `read_one(collection, *, lookup_field, lookup_value, context) -> dict | None`
- `read_many(collection, *, filters, context) -> list[dict]`
- `read_vector_search(collection, *, vector, top_k=10, filters, score_threshold=None, context) -> list[dict]`
  - requires `filters.level` (`text`, `chunks`, `sentence`, `words`)
- `read_vector_scroll(collection, *, filters=None, batch_size=256, with_vectors=False, with_payload=True, context) -> list[dict]` — full collection scan via `VectorDatabaseClient.scroll` (no `filters.level` requirement; optional `filters` are exact-match on payload keys when provided)

Reads through the configured `DatabaseClient`; raises `StorageError` on failure.

## Audit

Module path: `ianuacare.core.audit`

### `AuditService`

- `log_event(event_name: str, context: RequestContext, details: dict | None) -> None`

Writes to collection `audit_events`. **Do not** put PHI in `details`.

## Chatbot (`ianuacare.core.chatbot`)

Not re-exported from top-level `ianuacare`; import from `ianuacare.core.chatbot`. Overview and diagrams: see [RAG chatbot](chatbot.md).

### Types

Module path: `ianuacare.core.chatbot.message`

- **`Message`** — `role`: `user` | `assistant` | `system`; `content`: `str`.
- **`RetrievedPoint`** — `id`, `source_text`, `score`, `turn` — built from vector hits via `RetrievedPoint.from_vector_hit(hit, turn)`.

### `ConversationState`

Module path: `ianuacare.core.chatbot.chatbot`

Mutable session cache:

- `context: list[Message]` — transcript with roles; optional initial `system` message.
- `summary: str` — compressed history when size limits trigger.
- `retrieved_pool: list[RetrievedPoint]` — accumulated vector hits across turns (in-memory only).
- `turn_index: int` — completed user/assistant pair count.

Methods include `merge_and_rerank(...)`, `prune_pool(...)`, `append_turn(...)`, `total_chars()`.

### `Chatbot`

Module path: `ianuacare.core.chatbot.chatbot`

- Constructor: `reader: Reader`, `writer: Writer`, `llm: LLMModel` (configure generation parameters on `LLMModel` at construction — see [LLM generation parameters](llm-generation-params.md)), keyword-only `collection`, `filters`, optional `top_k`, `score_threshold`, `rerank_top_k`, `score_decay`, `pool_max_size`, `max_context_chars`, `system_prompt`, `max_retries`, `retry_base_delay`.
- `state: ConversationState` — public session handle.
- `inference(query, query_vector, context_request: RequestContext) -> str` — synchronous turn.
- `ainference(...) -> str` — async turn (`read_vector_search` runs in a thread pool; `llm.arun` with async retry).
- `astream(...) -> AsyncIterator[str]` — stream assistant fragments, then finalize with `finalize_stream_text`, then update state once (same atomicity rules as sync).

Retrieval uses `Reader.read_vector_search` (requires `filters["level"]` in `text` / `chunks` / `sentence` / `words`). Cross-turn reranking merges new hits with `retrieved_pool`, dedupes by `id`, applies decay on points from earlier turns only, keeps top `rerank_top_k`. State is updated **only after** a successful LLM response. `Writer.write_log` receives a **non-PHI** JSON line (turn index and content lengths only by default).

## Config

Module path: `ianuacare.core.config`

### `ConfigService`

- `get(key, default=None) -> Any`
- `set(key, value)` — for tests/dynamic config.

### `EnvConfigService`

- `get(key, default=None)` reads in-memory config first, then `IANUA_<KEY>` env vars.

## Logging

Module path: `ianuacare.core.logging`

### `StructuredLogger`

- `info()`, `warning()`, `error()` emit JSON logs with contextual fields.

## Presets

Module path: `ianuacare.presets`

### `create_stack(...)`

- Factory that wires `AuthService`, `Writer`, `Reader`, `Orchestrator`, and `Pipeline` from injected adapters.
- Accepts optional `vector_database: VectorDatabaseClient | None` and injects it into both `Writer` and `Reader`.
- Returned `IanuacareStack` exposes `pipeline` (compat facade), `pipeline_model` (`PipelineModel`), and `pipeline_database` (`PipelineDatabase`) for direct access; the database pipeline is wired with `embed_text_fn=orchestrator.embed_text` so vector search by `prompt` keeps working.

## Self-hosted audio emotion and local downloads

- `SelfHostedAudioEmotionProvider(endpoint_url, *, api_key=None, timeout_seconds=600.0, max_retries=2, post_fn=None, sleep_fn=None)` — JSON/base64 `wavlm-emotion` adapter; retries only 429 using `Retry-After`. Exported at provider, AI and package root levels.
- `Reader.read_bucket_to_local(collection, *, lookup_field, lookup_value, context, local_path=None)` — metadata plus absolute `audio_path`, or `None`. Downloads bytes; unique temporary destination by default, explicit paths must not exist. Caller owns cleanup.
- `InputDataParser` forwards audio sources and batch options for `audio_emotion`; `OutputDataParser` validates batch mean and per-segment structure.
