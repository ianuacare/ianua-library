# Changelog

## Unreleased

- **Text embeddings**: `TextEmbedder` rejects a provider batch whose vectors do not share one dimension. The document vector is no longer a prefix mean that drops extra components, and a shorter later vector no longer raises `IndexError`.
- **Large audio transcription memory**: `SpeechTranscriptionProvider` no longer decodes the whole file to split uploads above 25 MB. PCM/lossless containers (WAV, WAVEX, FLAC, AIFF) are streamed into mono PCM_16 WAV chunks at the source sample rate; every other format (MP3, OGG, M4A...) is first transcoded on disk by `ffmpeg` to 16 kHz mono PCM WAV, so a lossy file can no longer fail mid-decode after some chunks were already sent; without `ffmpeg` it falls back to the previous in-memory decode and logs a warning. Chunks stay under the 24 MB byte budget and are now also capped at 1200 s (relevant below 16 kHz). Offsets and result shape (`text`, `segments`, `words`) are unchanged; a 2-hour 16 kHz WAV now peaks at ~2 MiB of Python allocations instead of ~1.3 GiB. New constructor argument `ffmpeg_timeout_seconds` (default `900`): if `ffmpeg` times out or cannot decode the file, the partial output is removed and a `ValueError` is raised.
- **Speaker embedding cache**: `CamPlusPlusEmbedder` and `SpeakerEmbedder` expose `clear_cache()` and keep at most one decoded waveform (the previous one is dropped before decoding a new file). `DiarizationModel.run` clears the embedder cache when it finishes, also on error, so a long-lived worker no longer retains the audio of past meetings.

- **Speaker audio emotion**: self-hosted `wavlm-emotion` JSON/base64 provider with bounded 429 retries, lazy PCM16 WAV slicing, speaker filtering and duration-weighted ADV batches. Parsers preserve batch details; single-clip providers remain compatible.
- **Local storage reads**: `retrieve_to_local` downloads bucket bytes into a unique temporary or explicit new file, returning metadata plus `audio_path`. Applications own cleanup. See [Audio emotion](docs/audio-emotion.md).

- **Self-hosted embeddings**: `SelfHostedEmbeddingProvider` (`ianuacare.ai.providers`) embeds text through your own REST endpoint (`{"model": ..., "payload": {"texts": [...]}}` in, `embeddings` out). Batches long inputs preserving order, and takes `input_type` / `instruction` / `dimensions` as constructor defaults overridable per call via `params`. Usable directly as the `TextEmbedder` provider. Documentation: [Preconfigurations](docs/preconfigurations.md).
- **Vector upsert**: `DataValidator` now accepts `vector_field: "chunks"` on `run_vector("upsert", ...)` (aligned with `Writer.write_vector_upsert` and `Reader.read_vector_search`); one Qdrant point per chunk with id `{id_artefatto_trascrizione}:chunks:{index}`.
- **Audio emotion (REST-hosted)**: `RestHostedModelProvider` and `RestRequest` (`ianuacare.ai.providers`) with injectable `build_request`, `parse_response`, and `post_fn` (default stdlib HTTP). `AudioEmotionModel` (`ianuacare.ai.models.inference`) extends `NLPModel` and normalizes arousal/dominance/valence via `ModelOutNormalizer.normalize_audio_emotion`. Documentation: [Audio emotion](docs/audio-emotion.md).

## 0.3.0 - 2026-05-04

- **Pipeline / storage**: `PipelineDatabase.run_bucket` / `Pipeline.run_bucket` with `content_type` (`audio` | `text`) generalizes the former audio-only bucket flow; `Pipeline.run_audio` remains a convenience alias for `run_bucket(..., content_type="audio")` (`PipelineDatabase` exposes only `run_bucket`). Bucket audit events are `pipeline_bucket_started` / `pipeline_bucket_completed`. `Writer.write_bucket_*`, `Reader.read_bucket`, `DataValidator.validate_bucket_payload`, and stub presigned URL helpers on `InMemoryBucketClient` support the same contract in tests and production adapters.
- **Storage parsers**: `StorageInputParser` / `StorageOutputParser` now ship concrete behaviors. CRUD: optional caller-supplied `schema` projects records and coerces JSON Schema scalar types (`string` / `integer` / `number` / `boolean`) on `create` / `update`, validating `required` fields. Bucket: when `chunk_size` is set on `upload_direct`, the audio body is split into byte chunks; on `retrieve`, chunked records are recomposed into `content`. Vector: `upsert` artefatti are sanitized by dropping `None`-valued payload attributes; `search` / `scroll` results pass through a normalization that preserves point shape.
- **Storage timestamps**: `Writer.write_create` and `Writer.write_update` now stamp `created_at` and `updated_at` server-side using `utc_now` (ISO-8601 with `Z` suffix); caller-supplied values for these fields are overridden to keep the audit trail authoritative.
- **LLM input parser**: `InputDataParser` exposes a static `build_prompt(text, context, schema, extras)` and uses it from `_parse_llm_input`. With only `text` the prompt stays empty (backward compatible). Adding `context` / `schema` / `prompt_extras` produces a single labelled prompt with `[CONTEXT]`, `[SCHEMA]`, `[<EXTRA>]`, `[QUESTION]` sections; non-string values are JSON-serialized.
- **Pipeline facade deprecation**: `Pipeline` is deprecated in favor of the explicit `PipelineModel` + `PipelineDatabase` pair. Direct construction now emits a `DeprecationWarning`; `create_stack` continues to expose `stack.pipeline_model`, `stack.pipeline_database`, and `stack.pipeline` (suppressed warning) to keep migration friction-free.

## 0.2.0 - 2026-04-14

- Breaking refactor of `ianuacare.ai`:
  - removed legacy modules `ai.base`, `ai.provider`, `ai.nlp`, `ai.audio`, `ai.cv`, `ai.tabular`
  - introduced unified hierarchy under `ai.models.inference`
  - introduced provider contracts under `ai.providers` (`AIProvider`, `CallableProvider`, `TogetherAIProvider`, `SpeechTranscriptionProvider`)
  - introduced single concrete normalizer `ai.models.normalizer.ModelOutNormalizer`
  - introduced parser package `ai.parsers` (`BaseParser`, `PauseParser`, `SpectralParser`)
- Standardized model output as normalized `dict` artifacts consumed by `Orchestrator` / `Pipeline`.
- Updated top-level exports, tests, and documentation for the new API and migration path.
