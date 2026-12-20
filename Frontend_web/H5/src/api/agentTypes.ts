export type AgentAction = "in" | "out" | "interaction";

export interface AgentSession {
  id: number;
  title: string | null;
  created_at: string;
  updated_at: string;
}

export interface AgentCitation {
  event_id: number;
  recording_id: number;
  action_detail_id: number | null;
  human_id: string | null;
  action: AgentAction;
  started_at: string | null;
  shelf_id: number | null;
  levels: number | null;
  frame_index: number | null;
  captured_at: string | null;
}

/** One interaction on the anchor shelf level inside the trace window. */
export interface AgentTraceEvent {
  event_id: number;
  action: AgentAction;
  started_at: string | null;
  recording_id: number;
  camera_id: string | null;
  shelf_id: number | null;
  levels: number | null;
  /** Recording media URL (original variant) or null when the file is missing. */
  media_url: string | null;
  /** Seconds between the recording start and the event start. */
  offset_seconds: number | null;
  /** First usable keyframe of the event, or null. */
  thumbnail_url: string | null;
}

/** One identified person (or the merged unidentified entry when human_id is null). */
export interface AgentTracePerson {
  human_id: string | null;
  event_count: number;
  first_interacted_at: string | null;
  last_interacted_at: string | null;
  icon_url: string | null;
  icon_source: "frame" | "cover" | "none";
  timeline: AgentTraceEvent[];
}

export type AgentTraceConclusion =
  | "candidates_found"
  | "only_unknown_events"
  | "no_candidates_in_coverage"
  | "location_incomplete";

/** Structured lost-parcel trace attached to an assistant message. */
export interface AgentTrace {
  type: "parcel_lost_trace";
  parcel_no: string;
  conclusion: AgentTraceConclusion;
  anchor: {
    shelf_id: number | null;
    levels: number | null;
    pickup_code: string | null;
    inbound_at: string | null;
  };
  window: {
    window_start: string | null;
    window_end: string | null;
    window_source: string;
    anchor_outbound_at: string | null;
  };
  persons: AgentTracePerson[];
  unknown: AgentTracePerson | null;
  note: string;
}

export interface AgentMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  citations: AgentCitation[];
  attachments: AgentTrace[];
  created_at: string;
}

export interface AgentScope {
  human_id?: string;
  action?: AgentAction;
  camera_id?: string;
  shelf_id?: number;
  levels?: number;
  recording_id?: number;
  time_from?: string;
  time_to?: string;
}

export interface AgentStreamDone {
  type: "done";
  finish_reason: string;
  citation_count: number;
  attachment_count: number;
  session_id: number;
  message_id: number;
}

export type AgentStreamEvent =
  | { type: "delta"; text: string }
  | { type: "citation"; citation: AgentCitation }
  | { type: "trace"; trace: AgentTrace }
  | AgentStreamDone
  | { type: "error"; code: string; message: string; request_id: string };

export interface AgentEvent {
  id: number;
  human_id: string | null;
  action: AgentAction;
  camera_id: string | null;
  started_at: string | null;
  ended_at: string | null;
  recording_id: number;
  shelf_id: number | null;
  levels: number | null;
  review_reasons: string[];
  duration_ms: number | null;
}

export interface AgentRecording {
  id: number;
  started_at: string | null;
  ended_at: string | null;
  human_id: string | null;
  action: AgentAction | null;
  duration_ms: number | null;
  media_available: boolean;
  media_url: string | null;
  annotated_media_available: boolean;
  annotated_media_url: string | null;
  offset_seconds: number | null;
}

export interface AgentFrame {
  id: number;
  event_id: number;
  frame_index: number;
  shelf_id: number | null;
  levels: number | null;
  captured_at: string | null;
  frame_offset_seconds: number | null;
  image_available: boolean;
  image_url: string | null;
  annotated_image_available: boolean;
  annotated_image_url: string | null;
}

export interface AgentEventDetail {
  video_analysis: {
    status: "pending" | "running" | "completed" | "failed";
    description: string | null;
    interaction_review: { verdict: string } | null;
    error_code: string | null;
    finished_at: string | null;
  } | null;
  event: AgentEvent;
  recording: AgentRecording;
  frames: AgentFrame[];
  person: {
    human_id: string;
    cover_available: boolean;
    cover_url: string | null;
  } | null;
}
