CREATE TABLE IF NOT EXISTS video_analyses (
    event_id BIGINT PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('description', 'interaction')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','completed','failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    cycle_attempts INTEGER NOT NULL DEFAULT 0 CHECK (cycle_attempts BETWEEN 0 AND attempts),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    worker_id TEXT,
    lease_token UUID,
    lease_expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    description TEXT CHECK (btrim(description) <> ''),
    interaction_review JSONB,
    error_code TEXT CHECK (error_code ~ '^[a-z_]{1,64}$'),
    model TEXT NOT NULL,
    model_version TEXT,
    prompt_version TEXT,
    policy_version TEXT,
    sampling JSONB,
    duration_ms BIGINT,
    request_id TEXT,
    elapsed_ms BIGINT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    CHECK ((status = 'running') = (worker_id IS NOT NULL)),
    CHECK ((status = 'running') = (lease_token IS NOT NULL)),
    CHECK ((status = 'running') = (lease_expires_at IS NOT NULL)),
    CHECK ((status IN ('completed','failed')) = (finished_at IS NOT NULL)),
    CHECK ((status = 'failed') = (error_code IS NOT NULL)),
    CHECK ((status = 'completed') = (description IS NOT NULL)),
    CHECK ((status = 'completed' AND kind = 'interaction') = (interaction_review IS NOT NULL)),
    CHECK (interaction_review IS NULL OR (
        jsonb_typeof(interaction_review) = 'object'
        AND interaction_review->>'verdict' IN ('consistent','inconsistent','inconclusive')
        AND jsonb_typeof(interaction_review->'checks') = 'object'
        AND jsonb_typeof(interaction_review->'evidence') = 'array'
        AND (interaction_review#>'{observed,levels}' = 'null'::jsonb OR (
            jsonb_typeof(interaction_review#>'{observed,levels}') = 'number'
            AND interaction_review#>>'{observed,levels}' ~ '^([1-9]|1[0-9]|20)$'
        ))
    ) IS TRUE)
);

CREATE INDEX IF NOT EXISTS idx_video_analyses_due
    ON video_analyses (next_attempt_at, event_id) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_video_analyses_expired
    ON video_analyses (lease_expires_at) WHERE status = 'running';
