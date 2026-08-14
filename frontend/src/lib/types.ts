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

// --- Health -----------------------------------------------------------------

/** Whether each dependency can be reached. Mirrors
 * `api.routers.health.ReadinessResponse`. */
export interface ReadinessResponse {
  ready: boolean;
  /** Per-dependency verdict: `"ok"`, or a short reason it is not. */
  checks: Record<string, string>;
}

// --- Config -----------------------------------------------------------------

/** What this process is configured to run, and every registered alternative
 * -- `available` is what populates a strategy picker without a second
 * endpoint. Mirrors `api.routers.health.ConfigResponse`. */
export interface ConfigResponse {
  embedding_model: string;
  retriever: string;
  reranker: string | null;
  llm_provider: string;
  llm_model: string | null;
  pipeline: string;
  available: Record<string, string[]>;
  llm_providers: Record<string, boolean>;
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

/** One paper's share of a review or comparison -- the same shape either way,
 * since both fan out a `RetrievalAgent` per paper via `core.agents.papers`. */
export interface PaperContribution {
  checksum: string;
  title: string | null;
  authors: string[];
  year: number | null;
  passages_used: number;
  sufficient: boolean;
  error: string | null;
}

/** A critique agent's check of a synthesis, shared by review and comparison
 * (`core.agents.critique.Critique`). */
export interface Critique {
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
  papers: PaperContribution[];
  citations: Citation[];
  critique: Critique | null;
}

// --- Paper comparison ---------------------------------------------------

export interface ComparisonRequest {
  paper_ids: string[];
  focus?: string | null;
}

/** The `payload` half of a comparison job's result envelope, mirroring
 * `core.agents.compare.PaperComparison.to_payload`. */
export interface ComparisonPayload {
  focus: string;
  overview: string;
  methods: string;
  results: string;
  conclusions: string;
  agreements: string[];
  disagreements: string[];
  partial: boolean;
  papers: PaperContribution[];
  citations: Citation[];
  critique: Critique | null;
}

// --- Experiments ----------------------------------------------------------

export interface ExperimentRunRequest {
  retriever: string;
  reranker?: string | null;
  pipeline?: string | null;
  repeats?: number;
  dataset?: string | null;
  k?: number;
}

export interface Experiment {
  id: string;
  pipeline_config: Record<string, string | null>;
  dataset_ref: string;
  created_at: string;
}

/** How an experiment scored -- `metrics` mixes scalar values
 * (`recall_at_10`, `mrr`) with per-repeat arrays for the stochastic
 * pipeline metrics (`faithfulness_observations`, ...), keyed by name rather
 * than a fixed shape since `k` is part of the key. Mirrors
 * `api.schemas.experiments.EvaluationResponse`. */
export interface Evaluation {
  experiment_id: string;
  metrics: Record<string, number | number[]>;
  created_at: string;
}
