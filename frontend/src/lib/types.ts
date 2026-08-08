/** Mirrors the Pydantic schemas in `api/schemas/`. Keep in sync by hand --
 * there is no shared codegen between the two languages yet. */

export type PaperStatus = "processing" | "ready" | "failed";

export type JobStatus = "queued" | "running" | "succeeded" | "failed";

export type JobType =
  | "ingest"
  | "reindex"
  | "experiment"
  | "literature_review"
  | "comparison"
  | "evaluate";

export type SectionKind =
  | "front_matter"
  | "abstract"
  | "introduction"
  | "related_work"
  | "methodology"
  | "results"
  | "discussion"
  | "conclusion"
  | "references"
  | "appendix"
  | "acknowledgements"
  | "other";

// --- Common ---------------------------------------------------------------

export interface ErrorBody {
  code: string;
  message: string;
  details: unknown;
}

export interface ErrorEnvelope {
  error: ErrorBody;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

// --- Papers -----------------------------------------------------------------

export interface PaperSummary {
  id: string;
  checksum: string;
  title: string | null;
  authors: string[];
  year: number | null;
  status: PaperStatus;
  page_count: number;
  created_at: string | null;
}

export interface Paper extends PaperSummary {
  abstract: string | null;
  doi: string | null;
  keywords: string[];
  chunk_count: number;
}

export interface Chunk {
  id: string;
  index: number;
  text: string;
  page_number: number;
  section: SectionKind;
  section_title: string;
}

export interface UploadResponse {
  job_id: string;
  status: JobStatus;
  filename: string;
  checksum: string;
  duplicate: boolean;
}

export interface ReindexRequest {
  embedding_model?: string | null;
}

// --- Jobs -------------------------------------------------------------------

export interface JobResponse {
  id: string;
  type: JobType;
  status: JobStatus;
  result_ref: string | null;
  error: string | null;
  detail: Record<string, string>;
  result: Record<string, unknown> | null;
  created_at: string | null;
  completed_at: string | null;
}

// --- Query --------------------------------------------------------------

export interface QueryRequest {
  question: string;
  document_checksums?: string[] | null;
  sections?: SectionKind[] | null;
  stream?: boolean;
  include_chunks?: boolean;
  include_trace?: boolean;
}

export interface Citation {
  marker: number;
  chunk_id: string;
  document_checksum: string;
  page_number: number;
  section: SectionKind;
  text: string;
}

export interface RetrievedChunk {
  chunk_id: string;
  document_checksum: string;
  page_number: number;
  section: SectionKind;
  text: string;
  score: number;
}

export interface TraceEvent {
  agent: string;
  step: string;
  detail: Record<string, string>;
}

export interface QueryResponse {
  question: string;
  answer: string;
  citations: Citation[];
  grounded: boolean;
  pipeline: string;
  metadata: Record<string, string>;
  retrieved_chunks: RetrievedChunk[];
  prompt_chunks: RetrievedChunk[];
  trace: TraceEvent[];
}

// --- Literature review -------------------------------------------------

export interface LiteratureReviewRequest {
  topic: string;
  max_papers?: number | null;
}

export interface ReviewPaperContribution {
  checksum: string;
  title: string | null;
  authors: string[];
  year: number | null;
  passages_used: number;
  sufficient: boolean;
  error: string | null;
}

export interface ReviewCritique {
  supported: boolean;
  unsupported_claims: string[];
  invented_markers: number[];
}

/** The `payload` half of a literature-review job's result envelope
 * (`JobResponse.result.payload`), mirroring
 * `core.agents.review.LiteratureReview.to_payload`. */
export interface LiteratureReviewPayload {
  topic: string;
  summary: string;
  common_findings: string[];
  contradictions: string[];
  methodology_comparison: string;
  partial: boolean;
  papers: ReviewPaperContribution[];
  citations: Citation[];
  critique: ReviewCritique | null;
}
