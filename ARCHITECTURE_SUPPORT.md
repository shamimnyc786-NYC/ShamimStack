# Architecture Support Enhancements

This document summarizes the enhanced architecture support added to `heretic/model.py` for the `get_layer_modules` function.

## New Architectures Supported

### 1. Qwen3 Models
- **Attention**: Standard `self_attn` with `q_proj`, `k_proj`, `v_proj`, `o_proj`
- **Linear Attention**: `linear_attn` with `q_proj`, `k_proj`, `v_proj`, `o_proj` (sliding window attention)
- **Attention Norms**: `q_norm`, `k_norm` (RMSNorm on query and key)
- **MLP**: Standard `gate_proj`, `up_proj`, `down_proj`
- **MoE**: Mixtral-style experts with `w1`, `w2`, `w3` (gate, down, up)

### 2. DeepSeek-V2/V3 (MoE with MLA)
- **Multi-head Latent Attention (MLA)**:
  - `q_a_proj`, `q_b_proj` - compressed query projections
  - `kv_a_proj_with_mqa`, `kv_b_proj` - compressed key-value projections
- **MoE Experts**: Standard `gate_proj`, `up_proj`, `down_proj`
- **Shared Experts**: Non-routed experts with same projection names

### 3. GPT-OSS (Open Source GPT)
- **Attention**: Both `self_attn` and `linear_attn` paths
- **Attention Norms**: `q_norm`, `k_norm`
- **MoE**: Experts with `gate_proj`, `up_proj`, `down_proj`

### 4. Mistral-Nemo / Nemotron
- **Attention**: `qkv_proj` (combined) + `o_proj`
- **MLP**: Standard `gate_proj`, `up_proj`, `down_proj`

### 5. Granite MoE Hybrid
- **Shared MLP**: `shared_mlp` with `gate_proj`, `up_proj`, `down_proj`
- **MoE Layers**: `moe.experts` with `gate_proj`, `up_proj`, `down_proj`

### 6. Additional Standard Architectures
- **GPT-NeoX / Pythia**: `query_key_value` + `dense`, `dense_h_to_4h` + `dense_4h_to_h`
- **Falcon**: `query_key_value` + `dense`, parallel attention
- **MPT**: `Wqkv` + `out_proj`, `up_proj` + `down_proj` (in ffn)
- **Bloom**: `query_key_value` + `dense`
- **Starcoder**: `c_attn` + `c_proj`, `c_fc` + `c_proj`
- **OLMo**: `Wqkv` + `out_proj`, `up_proj` + `down_proj`

## Component Naming Convention

All components are mapped to standardized names for consistent abliteration:

| Component Type | Standardized Name |
|----------------|-------------------|
| Query Projection | `attn.q_proj` |
| Key Projection | `attn.k_proj` |
| Value Projection | `attn.v_proj` |
| Output Projection | `attn.o_proj` |
| Combined QKV | `attn.query_key_value` / `attn.Wqkv` / `attn.c_attn` / `attn.qkv_proj` |
| MLA Compressed | `attn.q_a_proj`, `attn.q_b_proj`, `attn.kv_a_proj_with_mqa`, `attn.kv_b_proj` |
| Attention Norms | `attn.q_norm`, `attn.k_norm` |
| Gate Projection | `mlp.gate_proj` |
| Up Projection | `mlp.up_proj` |
| Down Projection | `mlp.down_proj` |
| Combined MLP | `mlp.dense_h_to_4h`, `mlp.dense_4h_to_h`, `mlp.c_fc`, `mlp.c_proj` |
| Layer Norms | `norm.input_layernorm`, `norm.post_attention_layernorm`, `norm.norm_1`, `norm.norm_2`, `norm.ln_1`, `norm.ln_2` |

## Hybrid Model Handling

The `get_abliterable_components()` method scans **all layers** because hybrid models like:
- **Qwen3 MoE** - Some layers have standard attention, others have linear attention
- **DeepSeek** - Alternating dense and MoE layers
- **Granite** - Alternating shared_mlp and moe layers

...have different components on different layers.

## Usage

The enhanced function is backward compatible. Existing code using `get_layer_modules()` and `get_abliterable_components()` will automatically benefit from the expanded architecture support.

```python
model = HereticModel(settings)
components = model.get_abliterable_components()
# Returns all component names found across all layers
# e.g., ['attn.k_proj', 'attn.kv_a_proj_with_mqa', 'attn.kv_b_proj', ...]
```