from __future__ import annotations

from pathlib import Path

import torch
import typer
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, Field
from transformers import AutoModelForCausalLM, AutoTokenizer


DEFAULT_INSTRUCTION = "Given a survey form question, retrieve the document evidence that best answers it."
DEFAULT_SYSTEM_PROMPT = (
    'Judge whether the Document meets the requirements based on the Query and the Instruct provided. '
    'Note that the answer can only be "yes" or "no".'
)


class RerankRequest(BaseModel):
    model: str | None = None
    query: str
    documents: list[str] = Field(default_factory=list)
    instruction: str | None = None
    max_length: int = 8192
    batch_size: int = 4


class RerankResult(BaseModel):
    index: int
    score: float


class RerankResponse(BaseModel):
    results: list[RerankResult] = Field(default_factory=list)


class Qwen3Reranker:
    def __init__(
        self,
        model_path: str | Path,
        *,
        default_instruction: str = DEFAULT_INSTRUCTION,
    ) -> None:
        self.model_path = str(Path(model_path).expanduser())
        self.default_instruction = default_instruction
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(
            self.model_path,
            padding_side="left",
            trust_remote_code=True,
        )
        if self.tokenizer.pad_token is None and self.tokenizer.eos_token is not None:
            self.tokenizer.pad_token = self.tokenizer.eos_token

        model_kwargs: dict[str, object] = {"trust_remote_code": True}
        if self.device.type == "cuda":
            model_kwargs["torch_dtype"] = torch.bfloat16
        self.model = AutoModelForCausalLM.from_pretrained(self.model_path, **model_kwargs).eval()
        self.model.to(self.device)

        self.token_false_id = self.tokenizer.convert_tokens_to_ids("no")
        self.token_true_id = self.tokenizer.convert_tokens_to_ids("yes")
        if self.token_false_id < 0 or self.token_true_id < 0:
            raise RuntimeError("Failed to resolve yes/no token ids for Qwen reranker.")

        prefix = (
            "<|im_start|>system\n"
            f"{DEFAULT_SYSTEM_PROMPT}<|im_end|>\n"
            "<|im_start|>user\n"
        )
        suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        self.prefix_tokens = self.tokenizer.encode(prefix, add_special_tokens=False)
        self.suffix_tokens = self.tokenizer.encode(suffix, add_special_tokens=False)
        self.model_max_length = int(getattr(self.model.config, "max_position_embeddings", 32768))

    def _format_pair(self, query: str, document: str, instruction: str | None) -> str:
        effective_instruction = instruction or self.default_instruction
        return (
            f"<Instruct>: {effective_instruction}\n"
            f"<Query>: {query.strip()}\n"
            f"<Document>: {document.strip()}"
        )

    def _prepare_inputs(self, pairs: list[str], max_length: int) -> dict[str, torch.Tensor]:
        effective_max_length = max(256, min(max_length, self.model_max_length))
        available_tokens = max(32, effective_max_length - len(self.prefix_tokens) - len(self.suffix_tokens))
        tokenized = self.tokenizer(
            pairs,
            padding=False,
            truncation="longest_first",
            return_attention_mask=False,
            max_length=available_tokens,
        )
        input_ids = [
            [*self.prefix_tokens, *tokens, *self.suffix_tokens]
            for tokens in tokenized["input_ids"]
        ]
        padded = self.tokenizer.pad(
            {"input_ids": input_ids},
            padding=True,
            return_attention_mask=True,
            return_tensors="pt",
        )
        return {key: value.to(self.device) for key, value in padded.items()}

    @torch.inference_mode()
    def rerank(
        self,
        query: str,
        documents: list[str],
        *,
        instruction: str | None = None,
        max_length: int = 8192,
        batch_size: int = 4,
    ) -> list[RerankResult]:
        if not query.strip() or not documents:
            return []

        cleaned_documents = [document if isinstance(document, str) else str(document) for document in documents]
        pairs = [self._format_pair(query, document, instruction) for document in cleaned_documents]
        scored_results: list[RerankResult] = []
        effective_batch_size = max(1, batch_size)

        for start in range(0, len(pairs), effective_batch_size):
            batch_pairs = pairs[start : start + effective_batch_size]
            inputs = self._prepare_inputs(batch_pairs, max_length=max_length)
            logits = self.model(**inputs).logits[:, -1, :]
            true_logits = logits[:, self.token_true_id]
            false_logits = logits[:, self.token_false_id]
            yes_no_logits = torch.stack([false_logits, true_logits], dim=1)
            scores = torch.nn.functional.log_softmax(yes_no_logits, dim=1)[:, 1].exp().tolist()
            for offset, score in enumerate(scores):
                scored_results.append(RerankResult(index=start + offset, score=float(score)))

        scored_results.sort(key=lambda item: item.score, reverse=True)
        return scored_results


def create_app(service: Qwen3Reranker) -> FastAPI:
    api = FastAPI(title="Qwen3 Reranker", version="0.1.0")

    @api.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "model_path": service.model_path,
            "device": str(service.device),
        }

    @api.post("/rerank", response_model=RerankResponse)
    def rerank(request: RerankRequest) -> RerankResponse:
        results = service.rerank(
            request.query,
            request.documents,
            instruction=request.instruction,
            max_length=request.max_length,
            batch_size=request.batch_size,
        )
        return RerankResponse(results=results)

    return api


cli = typer.Typer(add_completion=False, no_args_is_help=True)


@cli.command()
def serve(
    model_path: str = typer.Option("/mnt/nvme/Qwen3-Reranker-8B", "--model-path"),
    host: str = typer.Option("0.0.0.0", "--host"),
    port: int = typer.Option(8002, "--port"),
    instruction: str = typer.Option(DEFAULT_INSTRUCTION, "--instruction"),
) -> None:
    service = Qwen3Reranker(model_path, default_instruction=instruction)
    uvicorn.run(create_app(service), host=host, port=port)


def main() -> None:
    cli()

if __name__ == "__main__":
    main()
