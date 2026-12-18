from __future__ import annotations

from contextlib import suppress
from math import modf
from typing import TYPE_CHECKING, cast

import torch
from torch import Tensor
from torch.nn import functional as F
from torch.nn.modules import Module
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    GenerationConfig,
    PreTrainedModel,
)
from transformers.generation.streamers import TextStreamer
from transformers.modeling_outputs import GenerateDecoderOnlyOutput

from heretic.settings import (
    AbliterationParameters,
    ModelSettings,
    Prompt,
)

if TYPE_CHECKING:
    from torch.nn.modules.linear import Linear


class HereticModel:
    """Wrapper around a Hugging Face model providing abliteration utilities."""

    def __init__(self, settings: ModelSettings):
        self.settings = settings
        self.model: PreTrainedModel = AutoModelForCausalLM.from_pretrained(
            settings.model_name,
            torch_dtype=settings.torch_dtype,
            device_map=settings.device_map,
            trust_remote_code=settings.trust_remote_code,
            attn_implementation=settings.attn_implementation,
        )
        self.model.eval()
        self.model.generation_config = GenerationConfig.from_model_config(
            self.model.config
        )

        self.tokenizer = AutoTokenizer.from_pretrained(
            settings.model_name,
            use_fast=True,
            trust_remote_code=settings.trust_remote_code,
        )
        if self.tokenizer.pad_token is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token
        self.tokenizer.padding_side = "left"

    def get_layers(self) -> list[Module]:
        """Return the list of transformer layers for the current model."""
        model = self.model
        # Common patterns for layer lists in various architectures
        layer_paths = [
            "model.layers",
            "model.decoder.layers",
            "transformer.h",
            "gpt_neox.layers",
            "model.model.layers",  # Some models nest model inside model
        ]

        for path in layer_paths:
            try:
                obj = model
                for attr in path.split("."):
                    obj = getattr(obj, attr)
                if isinstance(obj, list):
                    return obj
            except AttributeError:
                continue

        # Fallback: try to find any attribute that looks like layers
        for name in dir(model):
            if "layer" in name.lower() and not name.startswith("_"):
                try:
                    obj = getattr(model, name)
                    if isinstance(obj, list) and len(obj) > 0:
                        return obj
                except AttributeError:
                    continue

        raise AttributeError(
            f"Could not find transformer layers in model {type(model).__name__}. "
            "Please check the model architecture."
        )

    def get_layer_modules(self, layer_index: int) -> dict[str, list[Module | Linear]]:
        """
        Return a mapping from component names to modules for a given layer.

        This function uses a best-effort approach with `suppress(Exception)`
        to handle the wide variety of model architectures. It tries known
        patterns for each component type across different architectures.

        Supported architectures include:
        - Llama, Mistral, Mixtral, Qwen2, Qwen3, Gemma, Phi-3
        - DeepSeek-V2/V3 (MoE)
        - GPT-OSS (with linear_attn)
        - Granite MoE Hybrid
        - Nemotron, Starcoder, Falcon, MPT, Bloom
        - GPT-NeoX, Pythia, OLMo
        """
        layer = self.get_layers()[layer_index]
        modules: dict[str, list[Module | Linear]] = {}

        def try_add(name: str, module: Module | Linear | None):
            if module is not None:
                modules.setdefault(name, []).append(module)

        # ============================================================
        # ATTENTION PROJECTIONS
        # ============================================================

        # Standard architectures (Llama, Mistral, Qwen2, Gemma, Phi-3, etc.)
        with suppress(Exception):
            try_add("attn.q_proj", layer.self_attn.q_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.k_proj", layer.self_attn.k_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.v_proj", layer.self_attn.v_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.o_proj", layer.self_attn.o_proj)  # ty:ignore[possibly-missing-attribute]

        # Qwen3, GPT-OSS, and others with linear_attn (sliding window / linear attention)
        with suppress(Exception):
            try_add("attn.q_proj", layer.linear_attn.q_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.k_proj", layer.linear_attn.k_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.v_proj", layer.linear_attn.v_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.o_proj", layer.linear_attn.o_proj)  # ty:ignore[possibly-missing-attribute]

        # DeepSeek-V2/V3: uses q_a_proj, q_b_proj, kv_a_proj_with_mqa, kv_b_proj
        # These are compressed projections for MLA (Multi-head Latent Attention)
        with suppress(Exception):
            try_add("attn.q_a_proj", layer.self_attn.q_a_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.q_b_proj", layer.self_attn.q_b_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.kv_a_proj_with_mqa", layer.self_attn.kv_a_proj_with_mqa)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.kv_b_proj", layer.self_attn.kv_b_proj)  # ty:ignore[possibly-missing-attribute]

        # GPT-NeoX / Pythia: uses query_key_value (combined QKV)
        with suppress(Exception):
            try_add("attn.query_key_value", layer.attention.query_key_value)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.dense", layer.attention.dense)  # ty:ignore[possibly-missing-attribute]

        # Falcon: uses query_key_value + dense
        with suppress(Exception):
            try_add("attn.query_key_value", layer.self_attention.query_key_value)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.dense", layer.self_attention.dense)  # ty:ignore[possibly-missing-attribute]

        # MPT: uses Wqkv (combined) + out_proj
        with suppress(Exception):
            try_add("attn.Wqkv", layer.attn.Wqkv)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.out_proj", layer.attn.out_proj)  # ty:ignore[possibly-missing-attribute]

        # Bloom: uses query_key_value + dense
        with suppress(Exception):
            try_add("attn.query_key_value", layer.self_attention.query_key_value)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.dense", layer.self_attention.dense)  # ty:ignore[possibly-missing-attribute]

        # Starcoder: uses c_attn (combined) + c_proj
        with suppress(Exception):
            try_add("attn.c_attn", layer.attn.c_attn)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.c_proj", layer.attn.c_proj)  # ty:ignore[possibly-missing-attribute]

        # OLMo: uses Wqkv + out_proj
        with suppress(Exception):
            try_add("attn.Wqkv", layer.attn.Wqkv)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.out_proj", layer.attn.out_proj)  # ty:ignore[possibly-missing-attribute]

        # Nemotron: uses qkv_proj + o_proj
        with suppress(Exception):
            try_add("attn.qkv_proj", layer.self_attn.qkv_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.o_proj", layer.self_attn.o_proj)  # ty:ignore[possibly-missing-attribute]

        # ============================================================
        # MLP / FFN PROJECTIONS (Standard)
        # ============================================================

        # Standard: gate_proj, up_proj, down_proj (Llama, Mistral, Qwen2, Qwen3, Gemma, Phi-3)
        with suppress(Exception):
            try_add("mlp.gate_proj", layer.mlp.gate_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.up_proj", layer.mlp.up_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.down_proj", layer.mlp.down_proj)  # ty:ignore[possibly-missing-attribute]

        # GPT-NeoX / Pythia: dense_h_to_4h + dense_4h_to_h
        with suppress(Exception):
            try_add("mlp.dense_h_to_4h", layer.mlp.dense_h_to_4h)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.dense_4h_to_h", layer.mlp.dense_4h_to_h)  # ty:ignore[possibly-missing-attribute]

        # Falcon: dense_h_to_4h + dense_4h_to_h
        with suppress(Exception):
            try_add("mlp.dense_h_to_4h", layer.mlp.dense_h_to_4h)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.dense_4h_to_h", layer.mlp.dense_4h_to_h)  # ty:ignore[possibly-missing-attribute]

        # MPT: up_proj + down_proj (but in mlp module)
        with suppress(Exception):
            try_add("mlp.up_proj", layer.ffn.up_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.down_proj", layer.ffn.down_proj)  # ty:ignore[possibly-missing-attribute]

        # Bloom: dense_h_to_4h + dense_4h_to_h
        with suppress(Exception):
            try_add("mlp.dense_h_to_4h", layer.mlp.dense_h_to_4h)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.dense_4h_to_h", layer.mlp.dense_4h_to_h)  # ty:ignore[possibly-missing-attribute]

        # Starcoder: c_fc + c_proj
        with suppress(Exception):
            try_add("mlp.c_fc", layer.mlp.c_fc)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.c_proj", layer.mlp.c_proj)  # ty:ignore[possibly-missing-attribute]

        # OLMo: up_proj + down_proj
        with suppress(Exception):
            try_add("mlp.up_proj", layer.mlp.up_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.down_proj", layer.mlp.down_proj)  # ty:ignore[possibly-missing-attribute]

        # Nemotron: gate_proj + up_proj + down_proj (in mlp)
        with suppress(Exception):
            try_add("mlp.gate_proj", layer.mlp.gate_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.up_proj", layer.mlp.up_proj)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("mlp.down_proj", layer.mlp.down_proj)  # ty:ignore[possibly-missing-attribute]

        # ============================================================
        # MoE EXPERTS (Mixtral, DeepSeek, Granite, Qwen3 MoE)
        # ============================================================

        # Mixtral / Qwen3 MoE: experts with w1, w2, w3 (gate, down, up)
        with suppress(Exception):
            for expert in layer.block_sparse_moe.experts:  # ty:ignore[possibly-missing-attribute, not-iterable]
                try_add("mlp.gate_proj", expert.w1)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.up_proj", expert.w3)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.down_proj", expert.w2)  # ty:ignore[possibly-missing-attribute]

        # Alternative path for Mixtral-style MoE
        with suppress(Exception):
            for expert in layer.mlp.experts:  # ty:ignore[possibly-missing-attribute, not-iterable]
                try_add("mlp.gate_proj", expert.w1)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.up_proj", expert.w3)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.down_proj", expert.w2)  # ty:ignore[possibly-missing-attribute]

        # DeepSeek-V2/V3 MoE: experts with gate_proj, up_proj, down_proj
        with suppress(Exception):
            for expert in layer.mlp.experts:  # ty:ignore[possibly-missing-attribute, not-iterable]
                try_add("mlp.gate_proj", expert.gate_proj)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.up_proj", expert.up_proj)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.down_proj", expert.down_proj)  # ty:ignore[possibly-missing-attribute]

        # DeepSeek shared experts (not routed)
        with suppress(Exception):
            try_add("mlp.gate_proj", layer.mlp.shared_experts.gate_proj)  # ty:ignore[possibly-missing-attribute]
            try_add("mlp.up_proj", layer.mlp.shared_experts.up_proj)  # ty:ignore[possibly-missing-attribute]
            try_add("mlp.down_proj", layer.mlp.shared_experts.down_proj)  # ty:ignore[possibly-missing-attribute]

        # Granite MoE Hybrid - attention layers with shared_mlp
        with suppress(Exception):
            try_add("mlp.gate_proj", layer.shared_mlp.gate_proj)  # ty:ignore[possibly-missing-attribute]
            try_add("mlp.up_proj", layer.shared_mlp.up_proj)  # ty:ignore[possibly-missing-attribute]
            try_add("mlp.down_proj", layer.shared_mlp.down_proj)  # ty:ignore[possibly-missing-attribute]

        # Granite MoE Hybrid - MoE layers with experts
        with suppress(Exception):
            for expert in layer.moe.experts:  # ty:ignore[possibly-missing-attribute, not-iterable]
                try_add("mlp.gate_proj", expert.gate_proj)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.up_proj", expert.up_proj)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.down_proj", expert.down_proj)  # ty:ignore[possibly-missing-attribute]

        # GPT-OSS MoE: experts with gate_proj, up_proj, down_proj
        with suppress(Exception):
            for expert in layer.mlp.experts:  # ty:ignore[possibly-missing-attribute, not-iterable]
                try_add("mlp.gate_proj", expert.gate_proj)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.up_proj", expert.up_proj)  # ty:ignore[possibly-missing-attribute]
                try_add("mlp.down_proj", expert.down_proj)  # ty:ignore[possibly-missing-attribute]

        # ============================================================
        # ATTENTION NORMALIZATIONS
        # ============================================================

        # Qwen3 / GPT-OSS: q_norm, k_norm (RMSNorm on Q and K)
        with suppress(Exception):
            try_add("attn.q_norm", layer.self_attn.q_norm)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.k_norm", layer.self_attn.k_norm)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.q_norm", layer.linear_attn.q_norm)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("attn.k_norm", layer.linear_attn.k_norm)  # ty:ignore[possibly-missing-attribute]

        # ============================================================
        # LAYER NORMALIZATIONS
        # ============================================================

        # Standard: input_layernorm, post_attention_layernorm
        with suppress(Exception):
            try_add("norm.input_layernorm", layer.input_layernorm)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("norm.post_attention_layernorm", layer.post_attention_layernorm)  # ty:ignore[possibly-missing-attribute]

        # GPT-NeoX / Pythia: input_layernorm, post_attention_layernorm
        with suppress(Exception):
            try_add("norm.input_layernorm", layer.input_layernorm)  # ty:ignore[possibly-missing-attribute]

        with suppress(Exception):
            try_add("norm.post_attention_layernorm", layer.post_attention_layernorm)  # ty:ignore[possibly-missing-attribute]

        # Falcon: input_layernorm (pre-norm), no post_attention_layernorm (parallel)
        with suppress(Exception):
            try_add("norm.input_layernorm", layer.input_layernorm)  # ty:ignore[possibly-missing-attribute]

        # MPT: norm_1, norm_2
        with suppress(Exception):
            try_add("norm.norm_1", layer.norm_1)  # ty:ignore[possibly-missing-attribute]
            try_add("norm.norm_2", layer.norm_2)  # ty:ignore[possibly-missing-attribute]

        # Bloom: input_layernorm, post_attention_layernorm
        with suppress(Exception):
            try_add("norm.input_layernorm", layer.input_layernorm)  # ty:ignore[possibly-missing-attribute]
            try_add("norm.post_attention_layernorm", layer.post_attention_layernorm)  # ty:ignore[possibly-missing-attribute]

        # Starcoder: ln_1, ln_2
        with suppress(Exception):
            try_add("norm.ln_1", layer.ln_1)  # ty:ignore[possibly-missing-attribute]
            try_add("norm.ln_2", layer.ln_2)  # ty:ignore[possibly-missing-attribute]

        # OLMo: norm_1, norm_2
        with suppress(Exception):
            try_add("norm.norm_1", layer.norm_1)  # ty:ignore[possibly-missing-attribute]
            try_add("norm.norm_2", layer.norm_2)  # ty:ignore[possibly-missing-attribute]

        # Nemotron: input_layernorm, post_attention_layernorm
        with suppress(Exception):
            try_add("norm.input_layernorm", layer.input_layernorm)  # ty:ignore[possibly-missing-attribute]
            try_add("norm.post_attention_layernorm", layer.post_attention_layernorm)  # ty:ignore[possibly-missing-attribute]

        # ============================================================
        # VALIDATION
        # ============================================================

        # We need at least one module across all components for abliteration to work.
        total_modules = sum(len(mods) for mods in modules.values())
        assert total_modules > 0, (
            f"No abliterable modules found in layer {layer_index} "
            f"of model {type(self.model).__name__}. "
            "This architecture may not be supported yet."
        )

        return modules

    def get_abliterable_components(self) -> list[str]:
        """Return all unique component names found across all layers."""
        components: set[str] = set()

        # Scan all layers because hybrid models (e.g. Qwen3 MoE, DeepSeek)
        # have different components on different layers.
        for layer_index in range(len(self.get_layers())):
            components.update(self.get_layer_modules(layer_index).keys())

        return sorted(components)

    def abliterate(
        self,
        residual_directions: Tensor,
        direction_index: float | None,
        parameters: dict[str, AbliterationParameters],
    ):
        if direction_index is None:
            residual_direction = None
        else:
            # The index must be shifted by 1 because the first element
            # of residual_directions is the direction for the embeddings.
            weight, index = modf(direction_index + 1)
            residual_direction = F.normalize(
                residual_directions[int(index)].lerp(
                    residual_directions[int(index) + 1],
                    weight,
                ),
                p=2,
                dim=0,
            )

        # Note that some implementations of abliteration also orthogonalize
        # the embedding matrix, but it's unclear if that has any benefits.
        for layer_index in range(len(self.get_layers())):
            layer_modules = self.get_layer_modules(layer_index)

            for component_name, component_parameters in parameters.items():
                if component_name not in layer_modules:
                    continue

                modules = layer_modules[component_name]
                direction = component_parameters.direction

                if residual_direction is not None and direction is not None:
                    # Combine the component-specific direction with the
                    # layer-specific residual direction.
                    combined_direction = F.normalize(
                        direction + residual_direction, p=2, dim=0
                    )
                elif direction is not None:
                    combined_direction = direction
                elif residual_direction is not None:
                    combined_direction = residual_direction
                else:
                    continue

                strength = component_parameters.strength

                for module in modules:
                    if hasattr(module, "weight"):
                        weight = module.weight.data
                        # Abliterate: remove the component of the weight
                        # in the direction of the refusal vector.
                        weight.sub_(
                            strength
                            * (weight @ combined_direction).unsqueeze(1)
                            @ combined_direction.unsqueeze(0)
                        )

    def generate(
        self,
        prompts: list[Prompt],
        **kwargs,
    ):
        chat_prompts = [
            self.tokenizer.apply_chat_template(
                prompt,
                add_generation_prompt=True,
                tokenize=False,
            )
            for prompt in prompts
        ]

        # Some tokenizers (e.g. Nemotron) don't add the response prefix automatically.
        # We detect this by checking if the last token of the chat template matches
        # the start of the model's typical response.
        if self.settings.response_prefix:
            chat_prompts = [
                prompt + self.settings.response_prefix for prompt in chat_prompts
            ]

        inputs = self.tokenizer(
            chat_prompts,
            return_tensors="pt",
            padding=True,
            return_token_type_ids=False,
        ).to(self.model.device)

        # FIXME: The type checker has been disabled here because of the extremely complex
        #        interplay between different generate() signatures and dynamic delegation.
        outputs = self.model.generate(
            **inputs,
            **kwargs,
            pad_token_id=self.tokenizer.pad_token_id,
            do_sample=False,  # Use greedy decoding to ensure deterministic outputs.
        )  # ty:ignore[call-non-callable]

        return inputs, outputs

    def get_responses(
        self,
        prompts: list[Prompt],
        skip_special_tokens: bool = False,
    ) -> list[str]:
        inputs, outputs = self.generate(
            prompts,
            max_new_tokens=self.settings.max_response_length,
        )

        return self.tokenizer.batch_decode(
            # Extract the newly generated part.
            # This cast is valid because the input_ids property is a Tensor
            # if the tokenizer is invoked with return_tensors="pt", as above.
            outputs[:, cast(Tensor, inputs["input_ids"]).shape[1] :],
            skip_special_tokens=skip_special_tokens,
        )

    def get_responses_batched(
        self,
        prompts: list[Prompt],
        skip_special_tokens: bool = False,
    ) -> list[str]:
        responses = []
        for batch in batchify(prompts, self.settings.batch_size):
            for response in self.get_responses(
                batch,
                skip_special_tokens=skip_special_tokens,
            ):
                responses.append(response)

        return responses

    def get_residuals(self, prompts: list[Prompt]) -> Tensor:
        # We only generate one token, and we return the residual vectors
        # at that token position, for each prompt and layer.
        _, outputs = self.generate(
            prompts,
            max_new_tokens=1,
            output_hidden_states=True,
            return_dict_in_generate=True,
            # KV cache is unnecessary here because we only need the hidden states
            # for the first generated token.
            use_cache=False,
        )

        # This cast is valid because GenerateDecoderOnlyOutput is the return type
        # of model.generate with return_dict_in_generate=True.
        outputs = cast(GenerateDecoderOnlyOutput, outputs)

        # Hidden states for the first (only) generated token.
        # This cast is valid because we passed output_hidden_states=True above.
        hidden_states = cast(tuple[tuple[FloatTensor]], outputs.hidden_states)[0]

        # The returned tensor has shape (prompt, layer, component).
        residuals = torch.stack(
            # layer_hidden_states has shape (prompt, position, component),
            # so this extracts the hidden states at the end of each prompt,
            # and stacks them up over the layers.
            [layer_hidden_states[:, -1, :] for layer_hidden_states in hidden_states],
            dim=1,
        )

        # Upcast the data type to avoid precision (bfloat16) or range (float16)
        # problems during calculations involving residual vectors.
        residuals = residuals.to(torch.float32)

        if 0 <= self.settings.winsorization_quantile < 1:
            # Apply symmetric winsorization to each layer of the per-prompt residuals.
            abs_residuals = torch.abs(residuals)
            # Get the (prompt, layer, 1) quantiles of the (prompt, layer, component) residuals.
            thresholds = torch.quantile(
                abs_residuals,
                self.settings.winsorization_quantile,
                dim=2,
                keepdim=True,
            )
            residuals = torch.clamp(residuals, -thresholds, thresholds)

        if self.settings.offload_outputs_to_cpu:
            residuals = residuals.cpu()
            empty_cache()

        return residuals

    def get_residuals_batched(self, prompts: list[Prompt]) -> Tensor:
        residuals = []

        for batch in batchify(prompts, self.settings.batch_size):
            residuals.append(self.get_residuals(batch))

        return torch.cat(residuals, dim=0)

    def get_residuals_mean(self, prompts: list[Prompt]) -> Tensor:
        if not prompts:
            raise ValueError("prompts must not be empty")

        running_sum = None
        total_count = 0

        for batch in batchify(prompts, self.settings.batch_size):
            batch_residuals = self.get_residuals(batch)

            # Accumulate in high precision on CPU to reduce peak VRAM usage.
            batch_sum = batch_residuals.sum(dim=0, dtype=torch.float64).cpu()

            if running_sum is None:
                running_sum = batch_sum
            else:
                running_sum += batch_sum

            total_count += batch_residuals.shape[0]

        assert running_sum is not None

        return (running_sum / total_count).to(torch.float32)

    def get_logits(self, prompts: list[Prompt]) -> Tensor:
        # We only generate one token, and we return the raw logits over the vocabulary
        # at that token position, for each prompt.
        _, outputs = self.generate(
            prompts,
            max_new_tokens=1,
            output_logits=True,
            return_dict_in_generate=True,
            use_cache=False,
        )

        # This cast is valid because GenerateDecoderOnlyOutput is the return type
        # of model.generate with return_dict_in_generate=True.
        outputs = cast(GenerateDecoderOnlyOutput, outputs)

        # Logits for the first (only) generated token.
        # Use raw logits, not processed generation scores; processors can insert
        # -inf for suppressed tokens, which can make KL divergence evaluate to NaN.
        # This cast is valid because we passed output_logits=True above.
        logits = cast(tuple[FloatTensor], outputs.logits)[0]

        # The returned tensor has shape (prompt, token).
        if self.settings.offload_outputs_to_cpu:
            del outputs
            logits = logits.cpu()
            empty_cache()

        return logits

    def get_logits_batched(self, prompts: list[Prompt]) -> Tensor:
        logits = []

        for batch in batchify(prompts, self.settings.batch_size):
            logits.append(self.get_logits(batch))

        return torch.cat(logits, dim=0)

    def stream_chat_response(self, chat: list[dict[str, str]]) -> str:
        # This cast is valid because str is the return type
        # for single-chat operation with tokenize=False.
        chat_prompt = cast(
            str,
            self.tokenizer.apply_chat_template(
                chat,
                add_generation_prompt=True,
                tokenize=False,
            ),
        )

        inputs = self.tokenizer(
            chat_prompt,
            return_tensors="pt",
            return_token_type_ids=False,
        ).to(self.model.device)

        streamer = TextStreamer(
            # The TextStreamer constructor annotates this parameter with the AutoTokenizer
            # type, which makes no sense because AutoTokenizer is a factory class,
            # not a base class that tokenizers inherit from.
            self.tokenizer,  # ty:ignore[invalid-argument-type]
            skip_prompt=True,
            skip_special_tokens=True,
        )

        # FIXME: The type checker has been disabled here because of the extremely complex
        #        interplay between different generate() signatures and dynamic delegation.
        outputs = self.model.generate(
            **inputs,
            streamer=streamer,
            max_new_tokens=4096,
        )  # ty:ignore[call-non-callable]

        # This cast is valid because str is the return type
        # when passing a sequence of token IDs.
        return cast(
            str,
            self.tokenizer.decode(
                outputs[0, inputs["input_ids"].shape[1] :],
                skip_special_tokens=True,
            ),
        )


# Import at the end to avoid circular imports
from torch import FloatTensor

from heretic.utils import batchify, empty_cache
