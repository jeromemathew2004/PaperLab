# Decision: Embedding Models & LLMs

## Philosophy

The MVP should be **100% free to run locally** without requiring API keys or paid services.

The architecture should remain provider-agnostic so that cloud providers (OpenAI, Anthropic, Gemini, etc.) can be added later without modifying the core system.

The MVP should prioritize:

- Local execution
- Reproducibility
- Fast development
- Low hardware requirements
- Modularity

---

# Embedding Models

## Default Model

Use:

```
BAAI/bge-small-en-v1.5
```

### Reasons

- Excellent retrieval quality for its size
- Fast inference
- Small model (~130M parameters)
- Runs well on CPU
- Widely used in RAG systems
- Free and open source

---

## Secondary Model

Support:

```
intfloat/e5-base-v2
```

Purpose:

- Experiment comparison
- Demonstrate modular embedding support

Only one embedding model is required for the initial MVP implementation. Additional models should be added through the experiment framework.

---

# Embedding Architecture

Embedding models should be abstracted behind an interface.

Example:

```python
class Embedder(ABC):
    def embed_documents(...)
    def embed_query(...)
```

Implementations:

- HuggingFaceEmbedder (MVP)
- Future:
  - OpenAIEmbedder
  - JinaEmbedder
  - NomicEmbedder
  - GraniteEmbedder

The rest of the application must never depend directly on SentenceTransformers or HuggingFace APIs.

---

# Large Language Models

## Provider

Use:

```
Ollama
```

for the MVP.

Reasons:

- Completely free
- Local execution
- No API keys
- Easy setup
- Cross-platform
- Works well with Docker-based local development

Cloud providers will be added later.

---

## Default Model

Use:

```
llama3.2:3b
```

Reasons:

- Small enough to run on a 4 GB GPU
- Fast inference
- Good enough for development
- Stable
- Widely supported

---

## Alternative Model

Support:

```
qwen3:1.7b
```

This can be used on lower-end hardware or for faster experimentation.

---

# LLM Architecture

Create an abstract interface.

```python
class LLM(ABC):
    def generate(...)
```

Initial implementation:

- OllamaLLM

Future implementations:

- OpenAI
- Anthropic
- Gemini
- vLLM
- HuggingFace

Business logic must depend only on the interface.

---

# Configuration

Models should never be hardcoded.

Example:

```yaml
embedding:
  provider: huggingface
  model: BAAI/bge-small-en-v1.5

llm:
  provider: ollama
  model: llama3.2:3b
```

Changing the model should require only a configuration change.

---

# Startup Validation

On application startup:

1. Verify Ollama is installed.
2. Verify Ollama is running.
3. Verify the configured model exists.
4. Display a clear error if the model is missing.

Example:

```
Model 'llama3.2:3b' is not installed.

Run:

ollama pull llama3.2:3b
```

Do not attempt to automatically download models.

---

# Model Files

Model weights must **not** be included in the Git repository.

Users should install models separately using Ollama.

Example:

```bash
ollama pull llama3.2:3b
```

Embedding models will be downloaded automatically by HuggingFace/SentenceTransformers on first use and cached locally.

---

# Future Support

The architecture should allow adding:

## Embeddings

- jina-embeddings-v3
- nomic-embed-text
- BGE-M3
- OpenAI embeddings

## LLM Providers

- OpenAI
- Anthropic
- Gemini
- vLLM
- HuggingFace Transformers

No changes to the core application should be required when adding new providers.

Only new implementations of the existing interfaces should be added.
