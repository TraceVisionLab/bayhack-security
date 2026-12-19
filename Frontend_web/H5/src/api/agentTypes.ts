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

export interface AgentMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  citations: AgentCitation[];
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
  session_id: number;
  message_id: number;
}

export type AgentStreamEvent =
  | { type: "delta"; text: string }
  | { type: "citation"; citation: AgentCitation }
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
  event: AgentEvent;
  recording: AgentRecording;
  frames: AgentFrame[];
  person: {
    human_id: string;
    cover_available: boolean;
    cover_url: string | null;
  } | null;
}
