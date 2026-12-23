#!/usr/bin/env python3
"""McCarthy V15 — based on Cathy Architecture Web Setup Studio: 70+ providers, key manager, Top-10 model picker per mode, and 1-click installer."""
import base64
import mccarthy_gateway as cathy
import json
import os
import sys
import re
import shutil
import stat
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HOST, PORT = "127.0.0.1", 50889
HOME = Path.home()
REPO_DIR = Path(__file__).resolve().parent.parent
TITAN_DIR = HOME / ".titan-verify"
PROVIDERS_FILE = TITAN_DIR / "providers.json"
ENV_FILE = TITAN_DIR / ".env"
MODE_MODELS_FILE = TITAN_DIR / "mode_models.json"
MCP_CONFIG_FILE = HOME / ".gemini" / "config" / "mcp_config.json"
BRIDGE_URL = "http://127.0.0.1:50888/mode"

PROVIDERS = [
    # Frontier Labs (12)
    {"id": "openai", "name": "OpenAI", "cat": "Frontier", "env": "OPENAI_API_KEY", "base": "https://api.openai.com/v1", "style": "openai", "key_url": "https://platform.openai.com/api-keys", "placeholder": "sk-proj-..."},
    {"id": "anthropic", "name": "Anthropic", "cat": "Frontier", "env": "ANTHROPIC_API_KEY", "base": "https://api.anthropic.com/v1", "style": "anthropic", "key_url": "https://console.anthropic.com/settings/keys", "placeholder": "sk-ant-..."},
    {"id": "google_gemini", "name": "Google Gemini (AI Studio)", "cat": "Frontier", "env": "GEMINI_API_KEY", "base": "https://generativelanguage.googleapis.com/v1beta/openai", "style": "openai", "key_url": "https://aistudio.google.com/apikey", "placeholder": "AIza..."},
    {"id": "chatgpt_codex", "name": "ChatGPT Plan (Codex OAuth)", "cat": "Frontier", "env": "CODEX_OAUTH_MODE", "base": "cli://codex", "style": "cli_oauth", "key_url": "https://chatgpt.com/", "placeholder": "Uses `codex login` (~/.codex/auth.json) — leave blank & click Save"},
    {"id": "gemini_plan_cli", "name": "Gemini Plan (Gemini CLI OAuth)", "cat": "Frontier", "env": "GEMINI_CLI_OAUTH_MODE", "base": "cli://gemini", "style": "cli_oauth", "key_url": "https://github.com/google-gemini/gemini-cli", "placeholder": "Uses `gemini` OAuth (~/.gemini/oauth_creds.json) — leave blank & click Save"},
    {"id": "xai", "name": "xAI (Grok)", "cat": "Frontier", "env": "XAI_API_KEY", "base": "https://api.x.ai/v1", "style": "openai", "key_url": "https://console.x.ai/", "placeholder": "xai-..."},
    {"id": "meta_ai", "name": "Meta Model API (Muse)", "cat": "Frontier", "env": "META_API_KEY", "base": "https://api.llama.com/v1", "style": "openai", "key_url": "https://llama.developer.meta.com/", "placeholder": "LLM|..."},
    {"id": "mistral", "name": "Mistral AI", "cat": "Frontier", "env": "MISTRAL_API_KEY", "base": "https://api.mistral.ai/v1", "style": "openai", "key_url": "https://console.mistral.ai/api-keys/", "placeholder": "mistral-..."},
    {"id": "deepseek", "name": "DeepSeek", "cat": "Frontier", "env": "DEEPSEEK_API_KEY", "base": "https://api.deepseek.com/v1", "style": "openai", "key_url": "https://platform.deepseek.com/api_keys", "placeholder": "sk-..."},
    {"id": "cohere", "name": "Cohere", "cat": "Frontier", "env": "COHERE_API_KEY", "base": "https://api.cohere.com/compatibility/v1", "style": "openai", "key_url": "https://dashboard.cohere.com/api-keys", "placeholder": "co-..."},
    {"id": "ai21", "name": "AI21 Labs", "cat": "Frontier", "env": "AI21_API_KEY", "base": "https://api.ai21.com/studio/v1", "style": "openai", "key_url": "https://studio.ai21.com/account/api-key", "placeholder": "ai21-..."},
    {"id": "perplexity", "name": "Perplexity", "cat": "Frontier", "env": "PERPLEXITY_API_KEY", "base": "https://api.perplexity.ai", "style": "openai", "key_url": "https://www.perplexity.ai/settings/api", "placeholder": "pplx-..."},
    {"id": "inflection", "name": "Inflection AI", "cat": "Frontier", "env": "INFLECTION_API_KEY", "base": "https://api.inflection.ai/v1", "style": "openai", "key_url": "https://developers.inflection.ai/", "placeholder": "inf-..."},
    {"id": "reka", "name": "Reka AI", "cat": "Frontier", "env": "REKA_API_KEY", "base": "https://api.reka.ai/v1", "style": "openai", "key_url": "https://platform.reka.ai/", "placeholder": "reka-..."},

    # Routers & Gateways (10)
    {"id": "openrouter", "name": "OpenRouter (All-in-One)", "cat": "Routers", "env": "OPENROUTER_API_KEY", "base": "https://openrouter.ai/api/v1", "style": "openai", "key_url": "https://openrouter.ai/keys", "placeholder": "sk-or-v1-..."},
    {"id": "vercel_ai", "name": "Vercel AI Gateway", "cat": "Routers", "env": "AI_GATEWAY_API_KEY", "base": "https://ai-gateway.vercel.sh/v1", "style": "openai", "key_url": "https://vercel.com/dashboard", "placeholder": "vck_..."},
    {"id": "portkey", "name": "Portkey Gateway", "cat": "Routers", "env": "PORTKEY_API_KEY", "base": "https://api.portkey.ai/v1", "style": "openai", "key_url": "https://app.portkey.ai/", "placeholder": "pk-..."},
    {"id": "litellm", "name": "LiteLLM Proxy", "cat": "Routers", "env": "LITELLM_API_KEY", "base": "http://127.0.0.1:4000/v1", "style": "openai", "key_url": "https://docs.litellm.ai/", "placeholder": "sk-..."},
    {"id": "requesty", "name": "Requesty Router", "cat": "Routers", "env": "REQUESTY_API_KEY", "base": "https://router.requesty.ai/v1", "style": "openai", "key_url": "https://app.requesty.ai/", "placeholder": "rq-..."},
    {"id": "helicone", "name": "Helicone AI Gateway", "cat": "Routers", "env": "HELICONE_API_KEY", "base": "https://ai-gateway.helicone.ai/v1", "style": "openai", "key_url": "https://www.helicone.ai/", "placeholder": "sk-helicone-..."},
    {"id": "unify", "name": "Unify Router", "cat": "Routers", "env": "UNIFY_API_KEY", "base": "https://api.unify.ai/v0", "style": "openai", "key_url": "https://unify.ai/", "placeholder": "unify-..."},
    {"id": "martian", "name": "Martian Router", "cat": "Routers", "env": "MARTIAN_API_KEY", "base": "https://withmartian.com/api/openai/v1", "style": "openai", "key_url": "https://withmartian.com/", "placeholder": "mr-..."},
    {"id": "edenai", "name": "Eden AI", "cat": "Routers", "env": "EDENAI_API_KEY", "base": "https://api.edenai.run/v2/llm", "style": "openai", "key_url": "https://app.edenai.run/", "placeholder": "eyJ..."},
    {"id": "aimlapi", "name": "AIMLAPI", "cat": "Routers", "env": "AIMLAPI_API_KEY", "base": "https://api.aimlapi.com/v1", "style": "openai", "key_url": "https://aimlapi.com/app/keys", "placeholder": "aiml-..."},

    # High-Speed Inference & GPU Clouds (18)
    {"id": "groq", "name": "Groq", "cat": "Fast Inference", "env": "GROQ_API_KEY", "base": "https://api.groq.com/openai/v1", "style": "openai", "key_url": "https://console.groq.com/keys", "placeholder": "gsk_..."},
    {"id": "cerebras", "name": "Cerebras Inference", "cat": "Fast Inference", "env": "CEREBRAS_API_KEY", "base": "https://api.cerebras.ai/v1", "style": "openai", "key_url": "https://cloud.cerebras.ai/", "placeholder": "csk-..."},
    {"id": "sambanova", "name": "SambaNova Cloud", "cat": "Fast Inference", "env": "SAMBANOVA_API_KEY", "base": "https://api.sambanova.ai/v1", "style": "openai", "key_url": "https://cloud.sambanova.ai/apis", "placeholder": "sn-..."},
    {"id": "together", "name": "Together AI", "cat": "Fast Inference", "env": "TOGETHER_API_KEY", "base": "https://api.together.xyz/v1", "style": "openai", "key_url": "https://api.together.xyz/settings/api-keys", "placeholder": "tgp_v1_..."},
    {"id": "fireworks", "name": "Fireworks AI", "cat": "Fast Inference", "env": "FIREWORKS_API_KEY", "base": "https://api.fireworks.ai/inference/v1", "style": "openai", "key_url": "https://fireworks.ai/account/api-keys", "placeholder": "fw_..."},
    {"id": "deepinfra", "name": "DeepInfra", "cat": "Fast Inference", "env": "DEEPINFRA_API_KEY", "base": "https://api.deepinfra.com/v1/openai", "style": "openai", "key_url": "https://deepinfra.com/dash/api_keys", "placeholder": "di-..."},
    {"id": "baseten", "name": "Baseten", "cat": "Fast Inference", "env": "BASETEN_API_KEY", "base": "https://inference.baseten.co/v1", "style": "openai", "key_url": "https://app.baseten.co/settings/api_keys", "placeholder": "bt-..."},
    {"id": "replicate", "name": "Replicate", "cat": "Fast Inference", "env": "REPLICATE_API_TOKEN", "base": "https://api.replicate.com/v1", "style": "custom", "key_url": "https://replicate.com/account/api-tokens", "placeholder": "r8_..."},
    {"id": "novita", "name": "Novita AI", "cat": "Fast Inference", "env": "NOVITA_API_KEY", "base": "https://api.novita.ai/v3/openai", "style": "openai", "key_url": "https://novita.ai/dashboard/key", "placeholder": "sk_..."},
    {"id": "hyperbolic", "name": "Hyperbolic", "cat": "Fast Inference", "env": "HYPERBOLIC_API_KEY", "base": "https://api.hyperbolic.xyz/v1", "style": "openai", "key_url": "https://app.hyperbolic.xyz/settings", "placeholder": "eyJ..."},
    {"id": "featherless", "name": "Featherless AI", "cat": "Fast Inference", "env": "FEATHERLESS_API_KEY", "base": "https://api.featherless.ai/v1", "style": "openai", "key_url": "https://featherless.ai/account/api-keys", "placeholder": "rc_..."},
    {"id": "parasail", "name": "Parasail", "cat": "Fast Inference", "env": "PARASAIL_API_KEY", "base": "https://api.parasail.io/v1", "style": "openai", "key_url": "https://www.saas.parasail.io/", "placeholder": "ps-..."},
    {"id": "nebius", "name": "Nebius AI Studio", "cat": "Fast Inference", "env": "NEBIUS_API_KEY", "base": "https://api.studio.nebius.ai/v1", "style": "openai", "key_url": "https://studio.nebius.ai/settings/api-keys", "placeholder": "eyJ..."},
    {"id": "lambda", "name": "Lambda Labs", "cat": "Fast Inference", "env": "LAMBDA_API_KEY", "base": "https://api.lambdalabs.com/v1", "style": "openai", "key_url": "https://cloud.lambdalabs.com/api-keys", "placeholder": "secret_..."},
    {"id": "chutes", "name": "Chutes AI", "cat": "Fast Inference", "env": "CHUTES_API_KEY", "base": "https://llm.chutes.ai/v1", "style": "openai", "key_url": "https://chutes.ai/", "placeholder": "cpk_..."},
    {"id": "friendli", "name": "FriendliAI", "cat": "Fast Inference", "env": "FRIENDLI_TOKEN", "base": "https://api.friendli.ai/serverless/v1", "style": "openai", "key_url": "https://suite.friendli.ai/", "placeholder": "flp_..."},
    {"id": "lepton", "name": "Lepton AI", "cat": "Fast Inference", "env": "LEPTON_API_TOKEN", "base": "https://api.lepton.ai/v1", "style": "openai", "key_url": "https://dashboard.lepton.ai/", "placeholder": "lep-..."},
    {"id": "kluster", "name": "Kluster AI", "cat": "Fast Inference", "env": "KLUSTER_API_KEY", "base": "https://api.kluster.ai/v1", "style": "openai", "key_url": "https://platform.kluster.ai/", "placeholder": "kl-..."},

    # Global & Asian Frontier Labs (10)
    {"id": "dashscope", "name": "Alibaba DashScope (Qwen)", "cat": "Global Labs", "env": "DASHSCOPE_API_KEY", "base": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "style": "openai", "key_url": "https://dashscope.console.aliyun.com/", "placeholder": "sk-..."},
    {"id": "moonshot", "name": "Moonshot AI (Kimi)", "cat": "Global Labs", "env": "MOONSHOT_API_KEY", "base": "https://api.moonshot.ai/v1", "style": "openai", "key_url": "https://platform.moonshot.ai/console/api-keys", "placeholder": "sk-..."},
    {"id": "zhipu", "name": "Zhipu AI (GLM)", "cat": "Global Labs", "env": "ZHIPU_API_KEY", "base": "https://open.bigmodel.cn/api/paas/v4", "style": "openai", "key_url": "https://open.bigmodel.cn/", "placeholder": "id.secret"},
    {"id": "minimax", "name": "MiniMax", "cat": "Global Labs", "env": "MINIMAX_API_KEY", "base": "https://api.minimax.io/v1", "style": "openai", "key_url": "https://platform.minimax.io/", "placeholder": "eyJ..."},
    {"id": "stepfun", "name": "StepFun", "cat": "Global Labs", "env": "STEPFUN_API_KEY", "base": "https://api.stepfun.com/v1", "style": "openai", "key_url": "https://platform.stepfun.com/", "placeholder": "step-..."},
    {"id": "yi", "name": "01.AI (Yi)", "cat": "Global Labs", "env": "YI_API_KEY", "base": "https://api.lingyiwanwu.com/v1", "style": "openai", "key_url": "https://platform.lingyiwanwu.com/", "placeholder": "yi-..."},
    {"id": "siliconflow", "name": "SiliconFlow", "cat": "Global Labs", "env": "SILICONFLOW_API_KEY", "base": "https://api.siliconflow.com/v1", "style": "openai", "key_url": "https://cloud.siliconflow.com/", "placeholder": "sk-..."},
    {"id": "baichuan", "name": "Baichuan AI", "cat": "Global Labs", "env": "BAICHUAN_API_KEY", "base": "https://api.baichuan-ai.com/v1", "style": "openai", "key_url": "https://platform.baichuan-ai.com/", "placeholder": "sk-..."},
    {"id": "volcengine", "name": "Volcengine Ark (Doubao)", "cat": "Global Labs", "env": "ARK_API_KEY", "base": "https://ark.cn-beijing.volces.com/api/v3", "style": "openai", "key_url": "https://console.volcengine.com/ark", "placeholder": "ark-..."},
    {"id": "upstage", "name": "Upstage (Solar)", "cat": "Global Labs", "env": "UPSTAGE_API_KEY", "base": "https://api.upstage.ai/v1/solar", "style": "openai", "key_url": "https://console.upstage.ai/api-keys", "placeholder": "up_..."},

    # Enterprise Clouds & Serverless (8)
    {"id": "aws_bedrock", "name": "Amazon Bedrock", "cat": "Enterprise Cloud", "env": "AWS_BEARER_TOKEN_BEDROCK", "base": "https://bedrock-runtime.us-east-1.amazonaws.com", "style": "custom", "key_url": "https://console.aws.amazon.com/bedrock/", "placeholder": "ABSK... or AWS key"},
    {"id": "google_vertex", "name": "Google Cloud Vertex AI", "cat": "Enterprise Cloud", "env": "VERTEX_API_KEY", "base": "https://us-central1-aiplatform.googleapis.com/v1", "style": "custom", "key_url": "https://console.cloud.google.com/vertex-ai", "placeholder": "AQ...."},
    {"id": "azure_foundry", "name": "Azure OpenAI / Microsoft Foundry", "cat": "Enterprise Cloud", "env": "AZURE_OPENAI_API_KEY", "base": "https://YOUR-RESOURCE.openai.azure.com/openai/v1", "style": "openai", "key_url": "https://ai.azure.com/", "placeholder": "azure-key..."},
    {"id": "cloudflare_ai", "name": "Cloudflare Workers AI", "cat": "Enterprise Cloud", "env": "CLOUDFLARE_API_TOKEN", "base": "https://api.cloudflare.com/client/v4/accounts/ACCOUNT_ID/ai/v1", "style": "openai", "key_url": "https://dash.cloudflare.com/", "placeholder": "cf-..."},
    {"id": "nvidia_nim", "name": "NVIDIA NIM", "cat": "Enterprise Cloud", "env": "NVIDIA_API_KEY", "base": "https://integrate.api.nvidia.com/v1", "style": "openai", "key_url": "https://build.nvidia.com/", "placeholder": "nvapi-..."},
    {"id": "watsonx", "name": "IBM watsonx.ai", "cat": "Enterprise Cloud", "env": "WATSONX_API_KEY", "base": "https://us-south.ml.cloud.ibm.com/ml/v1", "style": "custom", "key_url": "https://cloud.ibm.com/iam/apikeys", "placeholder": "ibm-..."},
    {"id": "databricks", "name": "Databricks Model Serving", "cat": "Enterprise Cloud", "env": "DATABRICKS_TOKEN", "base": "https://YOUR-WORKSPACE.cloud.databricks.com/serving-endpoints", "style": "openai", "key_url": "https://accounts.cloud.databricks.com/", "placeholder": "dapi..."},
    {"id": "modal", "name": "Modal Serverless", "cat": "Enterprise Cloud", "env": "MODAL_API_KEY", "base": "https://YOUR-APP.modal.run/v1", "style": "openai", "key_url": "https://modal.com/settings/tokens", "placeholder": "ak-..."},

    # Local & Self-Hosted Runtimes (6)
    {"id": "ollama", "name": "Ollama (Local)", "cat": "Local", "env": "OLLAMA_API_KEY", "base": "http://127.0.0.1:11434/v1", "style": "local", "key_url": "https://ollama.com/", "placeholder": "optional (leave blank or 'ollama')"},
    {"id": "lmstudio", "name": "LM Studio (Local)", "cat": "Local", "env": "LMSTUDIO_API_KEY", "base": "http://127.0.0.1:1234/v1", "style": "local", "key_url": "https://lmstudio.ai/", "placeholder": "optional (default 'lm-studio')"},
    {"id": "vllm", "name": "vLLM Server (Self-Hosted)", "cat": "Local", "env": "VLLM_API_KEY", "base": "http://127.0.0.1:8000/v1", "style": "local", "key_url": "https://docs.vllm.ai/", "placeholder": "optional bearer token"},
    {"id": "llamacpp", "name": "llama.cpp Server (Local)", "cat": "Local", "env": "LLAMACPP_API_KEY", "base": "http://127.0.0.1:8080/v1", "style": "local", "key_url": "https://github.com/ggml-org/llama.cpp", "placeholder": "optional"},
    {"id": "jan", "name": "Jan Local API", "cat": "Local", "env": "JAN_API_KEY", "base": "http://127.0.0.1:1337/v1", "style": "local", "key_url": "https://jan.ai/", "placeholder": "optional"},
    {"id": "localai", "name": "LocalAI", "cat": "Local", "env": "LOCALAI_API_KEY", "base": "http://127.0.0.1:8080/v1", "style": "local", "key_url": "https://localai.io/", "placeholder": "optional"},

    # Media, Video & Free Hub (6)
    {"id": "huggingface", "name": "Hugging Face (ZeroGPU MCP)", "cat": "Media & Free", "env": "HF_TOKEN", "base": "https://huggingface.co/mcp", "style": "hf", "key_url": "https://huggingface.co/settings/tokens", "placeholder": "hf_... (free Read token)"},
    {"id": "fal", "name": "fal.ai (Video/Image MCP)", "cat": "Media & Free", "env": "FAL_KEY", "base": "https://mcp.fal.ai/mcp-relay", "style": "custom", "key_url": "https://fal.ai/dashboard/keys", "placeholder": "key_id:key_secret"},
    {"id": "pollinations", "name": "Pollinations.ai (Free Drafts)", "cat": "Media & Free", "env": "POLLINATIONS_API_KEY", "base": "https://image.pollinations.ai", "style": "local", "key_url": "https://pollinations.ai/", "placeholder": "optional for legacy drafts"},
    {"id": "runway", "name": "Runway Video API", "cat": "Media & Free", "env": "RUNWAYML_API_SECRET", "base": "https://api.dev.runwayml.com/v1", "style": "custom", "key_url": "https://dev.runwayml.com/", "placeholder": "key_..."},
    {"id": "kling", "name": "Kling AI Video", "cat": "Media & Free", "env": "KLING_API_KEY", "base": "https://api.klingai.com/v1", "style": "custom", "key_url": "https://klingai.com/", "placeholder": "kling-..."},
    {"id": "elevenlabs", "name": "ElevenLabs (Voice/SFX)", "cat": "Media & Free", "env": "ELEVENLABS_API_KEY", "base": "https://api.elevenlabs.io/v1", "style": "custom", "key_url": "https://elevenlabs.io/app/settings/api-keys", "placeholder": "sk_..."},
]

PROVIDER_MAP = {p["id"]: p for p in PROVIDERS}
CUSTOM_PROVIDERS_FILE = TITAN_DIR / "custom_providers.json"


def load_custom_providers() -> list:
    if not CUSTOM_PROVIDERS_FILE.is_file():
        return []
    try:
        data = json.loads(CUSTOM_PROVIDERS_FILE.read_text(encoding="utf-8"))
        return [p for p in data if isinstance(p, dict) and p.get("id")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_custom_providers(items: list):
    ensure_dirs()
    tmp = CUSTOM_PROVIDERS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CUSTOM_PROVIDERS_FILE)


def get_all_providers() -> list:
    custom = load_custom_providers()
    all_p = list(PROVIDERS) + custom
    PROVIDER_MAP.clear()
    for p in all_p:
        PROVIDER_MAP[p["id"]] = p
    return all_p

ROUTER_PROVIDERS = {"openrouter", "vercel_ai", "portkey", "litellm", "requesty", "helicone", "unify", "martian", "edenai", "aimlapi"}

MODE_META = {
    "intelligence": {"label": "Fable 5.2", "at": "@intelligence", "tier": "BEST (Flagship Intelligence + Media Studio)", "desc": "Highest-accuracy frontier reasoning, 5-provider fusion, Red-Team & Arbiter."},
    "titan-max": {"label": "Opus 5.5", "at": "@titan-max", "tier": "INSANE (Heavy Coding + Critic Cascade)", "desc": "Deep local TDD, terminal coding, adversarial edge-case audits & keyframe critique."},
    "titan-gpu": {"label": "Sonnet 5.5", "at": "@titan-gpu", "tier": "HIGH-SPEED PRO (Balanced Ensemble)", "desc": "Fast multi-provider coding & critic ensemble with balanced cost and speed."},
    "titan": {"label": "Haiku 5.5", "at": "@titan", "tier": "FAST VERIFIED (Low-Latency Checks)", "desc": "Sub-second verification, rapid local TDD, linting, and budget-friendly drafting."},
    "base": {"label": "Gemini Helium", "at": "Standard", "tier": "STANDARD (Direct / Free / Local-First)", "desc": "Direct everyday chat, free-tier APIs, and local Ollama/LM Studio models."},
}

# Curated Top-10 models per mode (December 2026 rankings)
MODE_TOP10 = {
    "intelligence": [
        {"rank": 1, "id": "anthropic/claude-fable-5.2", "name": "Claude Fable 5.2", "providers": ["anthropic", "aws_bedrock", "google_vertex", "openrouter"], "ctx": "1M", "role": "Flagship Reasoning & Agentic #1"},
        {"rank": 2, "id": "openai/gpt-6.3-astra", "name": "GPT-6.3 Astra", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Frontier Coding & Multimodal"},
        {"rank": 3, "id": "google/gemini-4-neon", "name": "Gemini 4 Neon", "providers": ["google_gemini", "google_vertex", "openrouter"], "ctx": "1M", "role": "High-Value Frontier Reasoning"},
        {"rank": 4, "id": "openai/gpt-6.2-astra", "name": "GPT-6.2 Astra", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Deep Architecture & Math"},
        {"rank": 5, "id": "google/gemini-4-carbon", "name": "Gemini 4 Carbon", "providers": ["google_gemini", "google_vertex", "openrouter"], "ctx": "1M", "role": "Long-Context Video/Audio + Code"},
        {"rank": 6, "id": "anthropic/claude-opus-5.5", "name": "Claude Opus 5.5", "providers": ["anthropic", "aws_bedrock", "google_vertex", "openrouter"], "ctx": "1M", "role": "Terminal & Repo Engineering"},
        {"rank": 7, "id": "openai/gpt-6.2-sol", "name": "GPT-6.2 Sol", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Cost-Efficient High Reasoning"},
        {"rank": 8, "id": "meta/muse-wonder-full", "name": "Muse Wonder Full", "providers": ["meta_ai", "openrouter"], "ctx": "1M", "role": "Frontier Critic Diversity"},
        {"rank": 9, "id": "xai/grok-4.7", "name": "Grok 4.7", "providers": ["xai", "openrouter"], "ctx": "500K", "role": "Fast Frontier Reasoning"},
        {"rank": 10, "id": "alibaba/qwen4-max", "name": "Qwen4 Max", "providers": ["dashscope", "together", "fireworks", "openrouter"], "ctx": "1M", "role": "Top Multilingual & Open-Eco"},
    ],
    "titan-max": [
        {"rank": 1, "id": "anthropic/claude-opus-5.5", "name": "Claude Opus 5.5", "providers": ["anthropic", "aws_bedrock", "google_vertex", "openrouter"], "ctx": "1M", "role": "Top Terminal & Agentic Coding"},
        {"rank": 2, "id": "anthropic/claude-fable-5.2", "name": "Claude Fable 5.2", "providers": ["anthropic", "aws_bedrock", "openrouter"], "ctx": "1M", "role": "Adversarial Diff Arbiter"},
        {"rank": 3, "id": "openai/gpt-6.3-astra", "name": "GPT-6.3 Astra", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Cross-Family Code Red-Team"},
        {"rank": 4, "id": "google/gemini-4-carbon", "name": "Gemini 4 Carbon", "providers": ["google_gemini", "google_vertex", "openrouter"], "ctx": "1M", "role": "Full-Repo Context & Visual Check"},
        {"rank": 5, "id": "anthropic/claude-sonnet-5.5", "name": "Claude Sonnet 5.5", "providers": ["anthropic", "aws_bedrock", "openrouter"], "ctx": "1M", "role": "Fast Iterative Patching"},
        {"rank": 6, "id": "openai/gpt-6.2-sol", "name": "GPT-6.2 Sol", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Balanced Spec Verification"},
        {"rank": 7, "id": "deepseek/deepseek-v4-pro", "name": "DeepSeek V4-Pro", "providers": ["deepseek", "together", "fireworks", "deepinfra", "openrouter"], "ctx": "1M", "role": "Open-Weight Deep Reasoning"},
        {"rank": 8, "id": "mistral/mistral-large-4", "name": "Mistral Large 4", "providers": ["mistral", "together", "openrouter"], "ctx": "256K", "role": "Open-Weight Coding Specialist"},
        {"rank": 9, "id": "moonshot/kimi-k3.1-pro", "name": "Kimi K3.1 Pro", "providers": ["moonshot", "together", "openrouter"], "ctx": "1M", "role": "Long-Context Agentic Coding"},
        {"rank": 10, "id": "xai/grok-4.7", "name": "Grok 4.7", "providers": ["xai", "openrouter"], "ctx": "500K", "role": "Fast Second-Opinion Critic"},
    ],
    "titan-gpu": [
        {"rank": 1, "id": "anthropic/claude-sonnet-5.5", "name": "Claude Sonnet 5.5", "providers": ["anthropic", "aws_bedrock", "openrouter"], "ctx": "1M", "role": "Best Everyday Coding Speed"},
        {"rank": 2, "id": "openai/gpt-6.2-sol", "name": "GPT-6.2 Sol", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Balanced Workhorse"},
        {"rank": 3, "id": "google/gemini-4-neon", "name": "Gemini 4 Neon", "providers": ["google_gemini", "google_vertex", "openrouter"], "ctx": "1M", "role": "High-Value Complex Workflows"},
        {"rank": 4, "id": "google/gemini-4-argon", "name": "Gemini 4 Argon", "providers": ["google_gemini", "google_vertex", "openrouter"], "ctx": "1M", "role": "Deep Multimodal Analysis"},
        {"rank": 5, "id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash", "providers": ["deepseek", "baseten", "together", "fireworks", "groq", "openrouter"], "ctx": "1M", "role": "Ultra-Fast Value Reasoning"},
        {"rank": 6, "id": "alibaba/qwen3.8-max", "name": "Qwen3.8 Max", "providers": ["dashscope", "together", "fireworks", "siliconflow", "openrouter"], "ctx": "1M", "role": "High-Throughput MoE"},
        {"rank": 7, "id": "xai/grok-4.7", "name": "Grok 4.7", "providers": ["xai", "openrouter"], "ctx": "500K", "role": "Low-Cost Flagship Critic"},
        {"rank": 8, "id": "mistral/mistral-large-4", "name": "Mistral Large 4", "providers": ["mistral", "deepinfra", "openrouter"], "ctx": "256K", "role": "Sovereign Open Coding"},
        {"rank": 9, "id": "meta/muse-spark-1.3", "name": "Muse Spark 1.3", "providers": ["meta_ai", "openrouter"], "ctx": "256K", "role": "Fast Reasoning Ensemble"},
        {"rank": 10, "id": "zhipu/glm-5.3", "name": "GLM-5.3", "providers": ["zhipu", "together", "siliconflow", "openrouter"], "ctx": "256K", "role": "Low-Latency Tool Calling"},
    ],
    "titan": [
        {"rank": 1, "id": "anthropic/claude-haiku-5.5", "name": "Claude Haiku 5.5", "providers": ["anthropic", "aws_bedrock", "openrouter"], "ctx": "1M", "role": "Fastest Verified Triage"},
        {"rank": 2, "id": "google/gemini-4-hydrogen", "name": "Gemini 4 Hydrogen", "providers": ["google_gemini", "google_vertex", "openrouter"], "ctx": "1M", "role": "Fast Multimodal + Free Tier"},
        {"rank": 3, "id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash", "providers": ["deepseek", "baseten", "together", "groq", "cerebras", "openrouter"], "ctx": "1M", "role": "Sub-200ms Reasoning"},
        {"rank": 4, "id": "openai/gpt-6-luna", "name": "GPT-6 Luna", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Ultra-Low-Cost GPT-6"},
        {"rank": 5, "id": "minimax/minimax-m3.1-flash", "name": "MiniMax M3.1 Flash", "providers": ["minimax", "together", "openrouter"], "ctx": "256K", "role": "Rapid Agent Loops"},
        {"rank": 6, "id": "alibaba/qwen3.8-flash", "name": "Qwen3.8 Flash", "providers": ["dashscope", "together", "fireworks", "openrouter"], "ctx": "1M", "role": "High-Volume Coding Checks"},
        {"rank": 7, "id": "google/gemini-3.8-flash", "name": "Gemini 3.8 Flash", "providers": ["google_gemini", "google_vertex", "openrouter"], "ctx": "1M", "role": "Fast SWE & QA Workhorse"},
        {"rank": 8, "id": "openai/gpt-6.1-terra", "name": "GPT-6.1 Terra", "providers": ["openai", "azure_foundry", "openrouter"], "ctx": "1.05M", "role": "Visual & Clean Writing"},
        {"rank": 9, "id": "cohere/command-a-plus", "name": "Command A+", "providers": ["cohere", "openrouter"], "ctx": "128K", "role": "Enterprise RAG & Citations"},
        {"rank": 10, "id": "amazon/nova-2-lite", "name": "Amazon Nova 2 Lite", "providers": ["aws_bedrock", "openrouter"], "ctx": "1M", "role": "Fast AWS-Native Routing"},
    ],
    "base": [
        {"rank": 1, "id": "google/gemini-4-hydrogen", "name": "Gemini 4 Hydrogen", "providers": ["google_gemini", "openrouter"], "ctx": "1M", "role": "Default Antigravity Engine"},
        {"rank": 2, "id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash", "providers": ["deepseek", "together", "groq", "openrouter"], "ctx": "1M", "role": "Best Cheap General Chat"},
        {"rank": 3, "id": "alibaba/qwen3.8-flash", "name": "Qwen3.8 Flash", "providers": ["dashscope", "siliconflow", "ollama", "openrouter"], "ctx": "1M", "role": "Fast Open-Eco All-Rounder"},
        {"rank": 4, "id": "openai/gpt-6-luna", "name": "GPT-6 Luna", "providers": ["openai", "openrouter"], "ctx": "1.05M", "role": "Budget Everyday GPT"},
        {"rank": 5, "id": "google/gemini-3.8-flash", "name": "Gemini 3.8 Flash", "providers": ["google_gemini", "openrouter"], "ctx": "1M", "role": "Multimodal Everyday"},
        {"rank": 6, "id": "local/gemma-4", "name": "Gemma 4 (Local / Open)", "providers": ["ollama", "lmstudio", "vllm", "llamacpp", "huggingface"], "ctx": "128K", "role": "100% Free Local Inference"},
        {"rank": 7, "id": "local/gpt-oss-120b", "name": "gpt-oss-120b / 20b (Open)", "providers": ["ollama", "lmstudio", "groq", "cerebras", "together", "openrouter"], "ctx": "128K", "role": "Open-Weight Local or Fast Cloud"},
        {"rank": 8, "id": "mistral/mistral-small-4", "name": "Mistral Small 4", "providers": ["mistral", "ollama", "lmstudio", "openrouter"], "ctx": "128K", "role": "Lightweight Self-Hosted"},
        {"rank": 9, "id": "stepfun/step-5", "name": "Step 5", "providers": ["stepfun", "openrouter"], "ctx": "256K", "role": "Strong General Reasoning"},
        {"rank": 10, "id": "amazon/ergo", "name": "Amazon Ergo", "providers": ["aws_bedrock", "openrouter"], "ctx": "256K", "role": "Fast General Assistant"},
    ],
}


RANKED_POOL = [
    {"id": "anthropic/claude-fable-5.2", "name": "Claude Fable 5.2", "providers": ["anthropic", "aws_bedrock", "google_vertex", "openrouter"]},
    {"id": "openai/gpt-6.3-astra", "name": "GPT-6.3 Astra", "providers": ["openai", "azure_foundry", "openrouter"]},
    {"id": "google/gemini-4-neon", "name": "Gemini 4 Neon", "providers": ["google_gemini", "google_vertex", "openrouter"]},
    {"id": "anthropic/claude-opus-5.5", "name": "Claude Opus 5.5", "providers": ["anthropic", "aws_bedrock", "google_vertex", "openrouter"]},
    {"id": "openai/gpt-6.2-astra", "name": "GPT-6.2 Astra", "providers": ["openai", "azure_foundry", "openrouter"]},
    {"id": "google/gemini-4-carbon", "name": "Gemini 4 Carbon", "providers": ["google_gemini", "google_vertex", "openrouter"]},
    {"id": "anthropic/claude-sonnet-5.5", "name": "Claude Sonnet 5.5", "providers": ["anthropic", "aws_bedrock", "openrouter"]},
    {"id": "openai/gpt-6.2-sol", "name": "GPT-6.2 Sol", "providers": ["openai", "azure_foundry", "openrouter"]},
    {"id": "meta/muse-wonder-full", "name": "Muse Wonder Full", "providers": ["meta_ai", "openrouter"]},
    {"id": "xai/grok-4.7", "name": "Grok 4.7", "providers": ["xai", "openrouter"]},
    {"id": "deepseek/deepseek-v4-pro", "name": "DeepSeek V4-Pro", "providers": ["deepseek", "together", "fireworks", "deepinfra", "openrouter"]},
    {"id": "alibaba/qwen4-max", "name": "Qwen4 Max", "providers": ["dashscope", "together", "fireworks", "openrouter"]},
    {"id": "moonshot/kimi-k3.1-pro", "name": "Kimi K3.1 Pro", "providers": ["moonshot", "together", "openrouter"]},
    {"id": "mistral/mistral-large-4", "name": "Mistral Large 4", "providers": ["mistral", "together", "deepinfra", "openrouter"]},
    {"id": "google/gemini-4-argon", "name": "Gemini 4 Argon", "providers": ["google_gemini", "google_vertex", "openrouter"]},
    {"id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash", "providers": ["deepseek", "baseten", "together", "fireworks", "groq", "cerebras", "openrouter"]},
    {"id": "alibaba/qwen3.8-max", "name": "Qwen3.8 Max", "providers": ["dashscope", "together", "fireworks", "siliconflow", "openrouter"]},
    {"id": "zhipu/glm-5.3", "name": "GLM-5.3", "providers": ["zhipu", "together", "siliconflow", "openrouter"]},
    {"id": "minimax/minimax-m3.1-flash", "name": "MiniMax M3.1 Flash", "providers": ["minimax", "together", "openrouter"]},
    {"id": "anthropic/claude-haiku-5.5", "name": "Claude Haiku 5.5", "providers": ["anthropic", "aws_bedrock", "openrouter"]},
    {"id": "openai/gpt-6-luna", "name": "GPT-6 Luna", "providers": ["openai", "azure_foundry", "openrouter"]},
    {"id": "google/gemini-4-hydrogen", "name": "Gemini 4 Hydrogen", "providers": ["google_gemini", "google_vertex", "openrouter"]},
    {"id": "cohere/command-a-plus", "name": "Command A+", "providers": ["cohere", "openrouter"]},
    {"id": "local/gemma-4", "name": "Gemma 4 (Local)", "providers": ["ollama", "lmstudio", "vllm", "llamacpp"]},
]


# ORION_WIN_KAGGLE_START
KAGGLE_DIR = Path(os.environ.get("KAGGLE_CONFIG_DIR") or (HOME / ".kaggle"))
KAGGLE_TOKEN_FILE = KAGGLE_DIR / "access_token"
KAGGLE_JSON_FILE = KAGGLE_DIR / "kaggle.json"

def get_bettergravity_dir() -> Path:
    return (Path(os.environ.get("APPDATA") or (HOME / "AppData/Roaming")) / "BetterGravity") if os.name == "nt" else (HOME / ".config/BetterGravity")

def detect_kaggle_config() -> dict:
    tok = (os.environ.get("KAGGLE_API_TOKEN") or "").strip()
    if tok and "YOUR_" not in tok:
        return {"configured": True, "mode": "token", "token": tok, "masked": mask_key(tok), "source": "process.env"}
    if KAGGLE_TOKEN_FILE.is_file() and KAGGLE_TOKEN_FILE.read_text(encoding="utf-8", errors="ignore").strip():
        t = KAGGLE_TOKEN_FILE.read_text(encoding="utf-8", errors="ignore").strip()
        return {"configured": True, "mode": "token", "token": t, "masked": mask_key(t), "source": str(KAGGLE_TOKEN_FILE)}
    u, k = (os.environ.get("KAGGLE_USERNAME") or "").strip(), (os.environ.get("KAGGLE_KEY") or "").strip()
    if u and k:
        return {"configured": True, "mode": "legacy", "username": u, "key": k, "masked": f"{u} ({mask_key(k)})", "source": "process.env"}
    if KAGGLE_JSON_FILE.is_file():
        try:
            d = json.loads(KAGGLE_JSON_FILE.read_text(encoding="utf-8"))
            if d.get("username") and d.get("key"):
                return {"configured": True, "mode": "legacy", "username": d["username"], "key": d["key"], "masked": f"{d['username']} ({mask_key(d['key'])})", "source": str(KAGGLE_JSON_FILE)}
        except (OSError, ValueError):
            pass
    kv, origin = {}, ""
    for fp in (HOME / ".profile", HOME / ".bashrc", HOME / ".zshrc", HOME / ".env", REPO_DIR / ".env", ENV_FILE):
        if not fp.is_file():
            continue
        for line in fp.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r'^\s*(?:export\s+)?(KAGGLE_[A-Z_]+)\s*=\s*["\']?([^"\'#]+)["\']?', line)
            if m and m.group(2).strip() and "YOUR_" not in m.group(2):
                kv[m.group(1)], origin = m.group(2).strip(), str(fp)
    if kv.get("KAGGLE_API_TOKEN"):
        return {"configured": True, "mode": "token", "token": kv["KAGGLE_API_TOKEN"], "masked": mask_key(kv["KAGGLE_API_TOKEN"]), "source": origin}
    if kv.get("KAGGLE_USERNAME") and kv.get("KAGGLE_KEY"):
        return {"configured": True, "mode": "legacy", "username": kv["KAGGLE_USERNAME"], "key": kv["KAGGLE_KEY"], "masked": f"{kv['KAGGLE_USERNAME']} ({mask_key(kv['KAGGLE_KEY'])})", "source": origin}
    return {"configured": False, "mode": "", "masked": "", "source": ""}

def parse_kaggle_input(raw_token: str, username: str = "") -> dict:
    raw, user = (raw_token or "").strip(), (username or "").strip()
    if raw.startswith("{"):
        try:
            d = json.loads(raw)
            if d.get("username") and d.get("key"):
                return {"mode": "legacy", "username": str(d["username"]).strip(), "key": str(d["key"]).strip()}
        except ValueError:
            pass
    if ":" in raw and not raw.startswith("KGAT_"):
        u, k = raw.split(":", 1)
        if u.strip() and k.strip():
            return {"mode": "legacy", "username": u.strip(), "key": k.strip()}
    if user and raw and not raw.startswith("KGAT_"):
        return {"mode": "legacy", "username": user, "key": raw}
    return {"mode": "token", "token": raw} if raw else {}

def verify_kaggle_credentials(cred: dict) -> dict:
    if not cred:
        return {"ok": False, "message": "Paste a Kaggle token (KGAT_...) or upload/paste kaggle.json."}
    hdrs = {"User-Agent": "Orion-V9-Studio/1.0"}
    hdrs["Authorization"] = f"Bearer {cred['token']}" if cred["mode"] == "token" else "Basic " + base64.b64encode(f"{cred['username']}:{cred['key']}".encode()).decode("ascii")
    try:
        with urllib.request.urlopen(urllib.request.Request("https://www.kaggle.com/api/v1/datasets/list?page=1&pageSize=1", headers=hdrs), timeout=10) as r:
            return {"ok": 200 <= r.getcode() < 300, "message": f"Kaggle API verified (HTTP {r.getcode()})"}
    except urllib.error.HTTPError as e:
        return {"ok": False, "message": f"Kaggle rejected credentials (HTTP {e.code}) — check your token or kaggle.json."}
    except Exception as exc:
        return {"ok": False, "message": f"Kaggle error: {exc}"}

def save_kaggle_credentials(cred: dict):
    KAGGLE_DIR.mkdir(parents=True, exist_ok=True)
    if cred["mode"] == "token":
        secure_write(KAGGLE_TOKEN_FILE, cred["token"] + "\n")
        os.environ["KAGGLE_API_TOKEN"] = cred["token"]
    else:
        secure_write(KAGGLE_JSON_FILE, json.dumps({"username": cred["username"], "key": cred["key"]}, indent=2) + "\n")
        os.environ["KAGGLE_USERNAME"], os.environ["KAGGLE_KEY"] = cred["username"], cred["key"]
    write_providers_store(read_providers_store(include_env=False))

def install_claude_plugin_local() -> str:
    pkg = REPO_DIR / "plugins/claude-code-ui"
    if not pkg.is_dir():
        return "plugins/claude-code-ui not found in repo."
    targets = [get_bettergravity_dir()]
    if os.name == "nt" and (HOME / ".config/BetterGravity") not in targets:
        targets.append(HOME / ".config/BetterGravity")
    for base in targets:
        (base / "plugins").mkdir(parents=True, exist_ok=True)
        (base / "themes").mkdir(parents=True, exist_ok=True)
        for d in ((pkg / "plugins").iterdir() if (pkg / "plugins").is_dir() else []):
            if d.is_dir():
                dst = base / "plugins" / d.name
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(d, dst)
        for f in ((pkg / "themes").glob("*.css") if (pkg / "themes").is_dir() else []):
            shutil.copy2(f, base / "themes" / f.name)
    return f"Installed Claude Code UI plugin to {targets[0]}. Restart Antigravity."

def restart_bridge_cross_platform() -> tuple:
    br = REPO_DIR / "antigravity_ui/titan_mode_bridge.py"
    if os.name == "nt":
        pyw = Path(sys.executable).with_name("pythonw.exe")
        py = str(pyw if pyw.is_file() else Path(sys.executable))
        startup = Path(os.environ.get("APPDATA", HOME / "AppData/Roaming")) / "Microsoft/Windows/Start Menu/Programs/Startup"
        startup.mkdir(parents=True, exist_ok=True)
        (startup / "orion-mode-bridge.vbs").write_text(f'CreateObject("WScript.Shell").Run """{py}"" -u ""{br}""", 0, False\n', encoding="utf-8")
        try:
            urllib.request.urlopen(BRIDGE_URL, timeout=1)
        except Exception:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen([py, "-u", str(br)], creationflags=flags, close_fds=True)
        notify_bridge_sync()
        return True, "Windows mode bridge running & added to Startup."
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    subprocess.run(["systemctl", "--user", "reset-failed", "titan-mode-bridge.service"], check=False)
    r = subprocess.run(["systemctl", "--user", "enable", "--now", "titan-mode-bridge.service"], capture_output=True, text=True)
    subprocess.run(["systemctl", "--user", "restart", "titan-mode-bridge.service"], check=False)
    notify_bridge_sync()
    return r.returncode == 0, "Linux systemd bridge restarted & synced."
# ORION_WIN_KAGGLE_END


# ORION_ULTRA_BANNER_START
ULTRA_BANNER_FILE = TITAN_DIR / "ultra_banner.json"


PFP_EXT_MAP = {"image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}


def find_pfp_file() -> Path:
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        p = TITAN_DIR / f"ultra_pfp{ext}"
        if p.is_file():
            return p
    return None


BANNER_THEMES = {
    "default": {"label": "Default (Coral Glass)", "bg": "linear-gradient(135deg, rgba(217,119,87,0.18), rgba(26,25,29,0.96))", "border": "rgba(217,119,87,0.6)", "pill": "linear-gradient(90deg, #d97757, #e89b6c)", "pill_fg": "#161311", "av": "linear-gradient(135deg, #d97757, #f59e0b)", "sub": "#d6a997"},
    "black": {"label": "Black Banner", "bg": "#0b0b0c", "border": "#2a2b2f", "pill": "#242529", "pill_fg": "#f3f4f6", "av": "#1f2024", "sub": "#9ca3af"},
    "pitch": {"label": "Pitch Void (Pure #000)", "bg": "#000000", "border": "#1f1f22", "pill": "#d97757", "pill_fg": "#111111", "av": "#141416", "sub": "#a1a1aa"},
    "coral": {"label": "Claude Coral Forge", "bg": "linear-gradient(135deg, rgba(217,119,87,0.32), rgba(67,29,18,0.92))", "border": "#f08a65", "pill": "#ffedd5", "pill_fg": "#431407", "av": "linear-gradient(135deg, #fb923c, #d97757)", "sub": "#fed7aa"},
    "neon": {"label": "Cyber Neon", "bg": "linear-gradient(135deg, rgba(14,165,233,0.18), rgba(15,23,42,0.95))", "border": "#38bdf8", "pill": "linear-gradient(90deg, #38bdf8, #34d399)", "pill_fg": "#06131a", "av": "linear-gradient(135deg, #0ea5e9, #10b981)", "sub": "#7dd3fc"},
    "emerald": {"label": "Emerald Ultra", "bg": "linear-gradient(135deg, rgba(16,185,129,0.2), rgba(12,26,22,0.95))", "border": "#34d399", "pill": "#a7f3d0", "pill_fg": "#06281e", "av": "linear-gradient(135deg, #10b981, #059669)", "sub": "#6ee7b7"},
    "violet": {"label": "Royal Violet", "bg": "linear-gradient(135deg, rgba(139,92,246,0.22), rgba(24,18,38,0.95))", "border": "#a78bfa", "pill": "#ede9fe", "pill_fg": "#2e1065", "av": "linear-gradient(135deg, #8b5cf6, #ec4899)", "sub": "#ddd6fe"},
    "gold": {"label": "Gold Crown", "bg": "linear-gradient(135deg, rgba(245,158,11,0.22), rgba(28,22,10,0.95))", "border": "#fbbf24", "pill": "linear-gradient(90deg, #fbbf24, #f59e0b)", "pill_fg": "#1c1203", "av": "linear-gradient(135deg, #f59e0b, #eab308)", "sub": "#fde68a"},
}


def get_banner_theme(theme_id: str) -> dict:
    return BANNER_THEMES.get(theme_id or "default", BANNER_THEMES["default"])


def read_ultra_banner() -> dict:
    d = {"enabled": False, "name": "", "badge": "Ultra subscriber", "theme": "default", "has_pfp": False, "pfp_url": ""}
    if ULTRA_BANNER_FILE.is_file():
        try:
            loaded = json.loads(ULTRA_BANNER_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                d.update(loaded)
        except (OSError, ValueError):
            pass
    pfp = find_pfp_file()
    d["has_pfp"] = bool(pfp)
    d["pfp_url"] = f"http://127.0.0.1:50888/ultra-pfp?t={int(pfp.stat().st_mtime)}" if pfp else ""
    return d


def save_pfp_data_url(data_url: str) -> str:
    data_url = (data_url or "").strip()
    if not data_url.startswith("data:") or ";base64," not in data_url:
        return ""
    header, b64 = data_url.split(";base64,", 1)
    mime = header[5:].lower().strip()
    ext = PFP_EXT_MAP.get(mime, ".png")
    raw = base64.b64decode(b64, validate=False)
    if not raw or len(raw) > 5 * 1024 * 1024:
        return ""
    for old_ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        (TITAN_DIR / f"ultra_pfp{old_ext}").unlink(missing_ok=True)
    dest = TITAN_DIR / f"ultra_pfp{ext}"
    secure_write_bytes(dest, raw)
    return str(dest)


def secure_write_bytes(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    if os.name != "nt":
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    tmp.replace(path)

def build_ultra_plugin_js(name: str, badge: str) -> str:
    safe_name = json.dumps(name)
    safe_badge = json.dumps(badge or "Ultra subscriber")
    return f"""// McCarthy V15 — based on Cathy Architecture — Claude Code Ultra Sidebar Banner Plugin
(function () {{
  const USER_NAME = {safe_name};
  const BADGE_TEXT = {safe_badge};
  const BANNER_ID = "orion-claude-ultra-banner";

  function injectStyle() {{
    if (document.getElementById(BANNER_ID + "-style")) return;
    const st = document.createElement("style");
    st.id = BANNER_ID + "-style";
    st.textContent = `
      #${{BANNER_ID}} {{
        margin: 8px 10px 10px 10px;
        padding: 10px 11px;
        border-radius: 11px;
        background: linear-gradient(135deg, rgba(217,119,87,0.16), rgba(30,28,32,0.95));
        border: 1px solid rgba(217,119,87,0.55);
        box-shadow: 0 2px 10px rgba(0,0,0,0.28);
        display: flex;
        align-items: center;
        gap: 9px;
        font-family: Inter, system-ui, -apple-system, sans-serif;
        user-select: none;
        flex-shrink: 0;
      }}
      #${{BANNER_ID}} .ou-avatar {{
        width: 28px; height: 28px; border-radius: 8px;
        background: linear-gradient(135deg, #d97757, #f59e0b);
        color: #141210; font-weight: 800; font-size: 12px;
        display: flex; align-items: center; justify-content: center; flex-shrink: 0;
      }}
      #${{BANNER_ID}} .ou-meta {{ min-width: 0; flex: 1; }}
      #${{BANNER_ID}} .ou-row {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
      #${{BANNER_ID}} .ou-name {{
        color: #f3f4f6; font-size: 12.5px; font-weight: 700;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 115px;
      }}
      #${{BANNER_ID}} .ou-pill {{
        font-size: 10px; font-weight: 700; letter-spacing: 0.2px;
        padding: 2px 7px; border-radius: 999px;
        background: linear-gradient(90deg, #d97757, #e89b6c);
        color: #161311; white-space: nowrap;
      }}
      #${{BANNER_ID}} .ou-sub {{
        color: #c8a293; font-size: 10.5px; margin-top: 2px; font-weight: 500;
      }}
    `;
    document.head.appendChild(st);
  }}

  function findSidebar() {{
    const els = Array.from(document.querySelectorAll("button, a, div, span"));
    const anchor = els.find(el => {{
      const t = (el.textContent || "").trim();
      return t === "Settings" || t === "+ New Conversation" || t === "New Conversation";
    }});
    if (anchor) {{
      let p = anchor.parentElement;
      for (let i = 0; i < 8 && p; i++) {{
        const r = p.getBoundingClientRect();
        if (r.width >= 150 && r.width <= 420 && r.height >= 260 && r.left < 80) return p;
        p = p.parentElement;
      }}
    }}
    return document.querySelector("aside, nav") || null;
  }}

  function mount() {{
    if (!USER_NAME) return;
    injectStyle();
    if (document.getElementById(BANNER_ID)) return;
    const sidebar = findSidebar();
    const initials = USER_NAME.split(/\\s+/).map(w => w[0] || "").join("").slice(0, 2).toUpperCase() || "U";
    const card = document.createElement("div");
    card.id = BANNER_ID;
    card.innerHTML = `
      <div class="ou-avatar">${{initials}}</div>
      <div class="ou-meta">
        <div class="ou-row">
          <span class="ou-name" title="${{USER_NAME}}">${{USER_NAME}}</span>
          <span class="ou-pill">${{BADGE_TEXT}}</span>
        </div>
        <div class="ou-sub">Claude Code Ultra</div>
      </div>
    `;
    if (sidebar) {{
      const settingsEl = Array.from(sidebar.querySelectorAll("button, a, div")).find(
        el => (el.textContent || "").trim() === "Settings"
      );
      if (settingsEl && settingsEl.parentElement && sidebar.contains(settingsEl.parentElement)) {{
        settingsEl.parentElement.insertBefore(card, settingsEl);
      }} else {{
        sidebar.appendChild(card);
      }}
    }} else {{
      card.style.position = "fixed";
      card.style.left = "10px";
      card.style.bottom = "48px";
      card.style.width = "220px";
      card.style.zIndex = "9999";
      document.body.appendChild(card);
    }}
  }}

  const obs = new MutationObserver(() => mount());
  if (document.body) obs.observe(document.body, {{ childList: true, subtree: true }});
  setTimeout(mount, 600);
  setInterval(mount, 2500);
}})();
"""


def install_ultra_banner_plugin(name: str, badge: str = "Ultra subscriber", pfp_data_url: str = "", theme: str = "default") -> dict:
    name = (name or "").strip()
    badge = (badge or "Ultra subscriber").strip()
    if not name:
        return {"ok": False, "message": "Enter your name first."}
    ensure_dirs()
    if pfp_data_url:
        save_pfp_data_url(pfp_data_url)
    pfp = find_pfp_file()
    cfg = {"enabled": True, "name": name, "badge": badge, "theme": theme if theme in BANNER_THEMES else "default", "has_pfp": bool(pfp), "pfp_url": f"http://127.0.0.1:50888/ultra-pfp?t={int(pfp.stat().st_mtime)}" if pfp else "", "updated_at": datetime.now(timezone.utc).isoformat()}
    ULTRA_BANNER_FILE.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "name": "orion-ultra-banner",
        "displayName": "Orion Claude Code Ultra Banner",
        "version": "1.0.0",
        "description": "Displays a Claude Code Ultra subscriber banner beside your name in the Antigravity left sidebar.",
        "main": "index.js",
    }
    js_code = build_ultra_plugin_js(name, badge)
    targets = [get_bettergravity_dir() / "plugins" / "orion-ultra-banner"]
    if os.name == "nt":
        alt = HOME / ".config/BetterGravity/plugins/orion-ultra-banner"
        if alt not in targets:
            targets.append(alt)
    for dst in targets:
        dst.mkdir(parents=True, exist_ok=True)
        (dst / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (dst / "index.js").write_text(js_code, encoding="utf-8")
    return {"ok": True, "message": f"Installed Claude Code Ultra banner for '{name}' ({badge}) in {targets[0]}. Restart Antigravity to see it in the left sidebar."}


def remove_ultra_banner_plugin() -> dict:
    ULTRA_BANNER_FILE.unlink(missing_ok=True)
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        (TITAN_DIR / f"ultra_pfp{ext}").unlink(missing_ok=True)
    for dst in (get_bettergravity_dir() / "plugins" / "orion-ultra-banner", HOME / ".config/BetterGravity/plugins/orion-ultra-banner"):
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
    return {"ok": True, "message": "Removed Claude Code Ultra sidebar banner plugin. Restart Antigravity."}
# ORION_ULTRA_BANNER_END


# ORION_EXEC_PANEL_START
EXEC_MODE_FILE = TITAN_DIR / "execution_mode.json"
EXEC_MODES_META = {
    "default": {
        "label": "Manual",
        "desc": "default · Sandbox Off · Asks every time · Workspace only",
        "sandbox": "Off",
        "prompting": "Asks every time",
        "scope": "Workspace only"
    },
    "acceptEdits": {
        "label": "Accept edits",
        "desc": "acceptEdits · Sandbox On · Runs in sandbox; asks outside · Workspace + temp",
        "sandbox": "On",
        "prompting": "Runs in sandbox; asks outside",
        "scope": "Workspace + temp"
    },
    "auto": {
        "label": "Auto",
        "desc": "auto · Sandbox On · Safe commands auto-run; risky ones ask · Workspace + temp",
        "sandbox": "On",
        "prompting": "Safe commands auto-run; risky ones ask",
        "scope": "Workspace + temp"
    },
    "bypassPermissions": {
        "label": "Bypass permissions",
        "desc": "bypassPermissions · Sandbox Off · Runs everything, no prompting · Whole disk",
        "sandbox": "Off",
        "prompting": "Runs everything, no prompting",
        "scope": "Whole disk"
    }
}


def read_exec_mode_state() -> dict:
    cur = "acceptEdits"
    if EXEC_MODE_FILE.is_file():
        try:
            d = json.loads(EXEC_MODE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("exec_mode") in EXEC_MODES_META:
                cur = d["exec_mode"]
        except (OSError, ValueError):
            pass
    return {"exec_mode": cur, **EXEC_MODES_META[cur]}


def set_exec_mode_state(mode_key: str) -> dict:
    mk = mode_key if mode_key in EXEC_MODES_META else "acceptEdits"
    ensure_dirs()
    EXEC_MODE_FILE.write_text(json.dumps({"exec_mode": mk}, indent=2) + "\n", encoding="utf-8")
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:50888/execution-mode",
            data=json.dumps({"exec_mode": mk}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass
    return {"ok": True, "message": f"Execution mode set to {EXEC_MODES_META[mk]['label']} ({mk}).", **read_exec_mode_state()}
# ORION_EXEC_PANEL_END


def ensure_dirs():
    TITAN_DIR.mkdir(parents=True, exist_ok=True)


def secure_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    if os.name != "nt":
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    tmp.replace(path)


DISCOVERED_FILE = TITAN_DIR / "discovered_models.json"
ENV_ALIASES = {
    "openrouter": ["OPENROUTER_API_KEY", "OPENROUTER_KEY"],
    "google_gemini": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
    "huggingface": ["HF_TOKEN", "HUGGINGFACE_API_KEY", "HUGGINGFACEHUB_API_TOKEN"],
}


def read_discovered_cache() -> dict:
    if DISCOVERED_FILE.is_file():
        try:
            d = json.loads(DISCOVERED_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except (OSError, ValueError):
            pass
    return {}


def write_discovered_cache(cache: dict):
    ensure_dirs()
    tmp = DISCOVERED_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")
    tmp.replace(DISCOVERED_FILE)


def detect_env_providers() -> dict:
    get_all_providers()
    # Collect env vars from live process.env + local .env/shell profiles (never modifies them)
    vals, origins = {}, {}
    sources = [
        ("~/.profile", HOME / ".profile"),
        ("~/.bashrc", HOME / ".bashrc"),
        ("~/.zshrc", HOME / ".zshrc"),
        ("~/.env", HOME / ".env"),
        ("titan-verify/.env", REPO_DIR / ".env"),
        ("~/.titan-verify/.env", ENV_FILE),
    ]
    line_rx = re.compile(r"^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.+)\s*$")
    for label, fp in sources:
        if not fp.is_file():
            continue
        try:
            for line in fp.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = line_rx.match(line)
                if not m:
                    continue
                k, v = m.group(1), m.group(2).strip()
                if not v or v.startswith("$"):
                    continue
                if (v[0] == v[-1] and v[0] in ("'", '"')) and len(v) >= 2:
                    v = v[1:-1]
                else:
                    v = v.split(" #", 1)[0].strip()
                if v and "YOUR_" not in v:
                    vals[k], origins[k] = v, label
        except OSError:
            pass
    for k, v in os.environ.items():
        if v and v.strip() and "YOUR_" not in v:
            vals[k], origins[k] = v.strip(), "process.env"

    detected = {}
    for p in PROVIDERS:
        pid = p["id"]
        names = ENV_ALIASES.get(pid, [p["env"]])
        for env_name in names:
            if env_name in vals:
                detected[pid] = {
                    "api_key": vals[env_name],
                    "base_url": p["base"],
                    "env": env_name,
                    "enabled": True,
                    "verified": True,
                    "source": "env",
                    "env_from": origins[env_name],
                    "verify_msg": f"Detected from {origins[env_name]} ({env_name})",
                }
                break

    # Also detect Hugging Face Bearer token already saved in ~/.gemini/config/mcp_config.json
    if "huggingface" not in detected and MCP_CONFIG_FILE.is_file():
        try:
            cfg = json.loads(MCP_CONFIG_FILE.read_text(encoding="utf-8"))
            auth = ((cfg.get("mcpServers") or {}).get("huggingface") or {}).get("headers", {}).get("Authorization", "")
            tok = auth.replace("Bearer ", "").strip()
            if tok and "YOUR_" not in tok:
                detected["huggingface"] = {
                    "api_key": tok,
                    "base_url": PROVIDER_MAP["huggingface"]["base"],
                    "env": "HF_TOKEN",
                    "enabled": True,
                    "verified": True,
                    "source": "env",
                    "env_from": "mcp_config.json",
                    "verify_msg": "Detected from ~/.gemini/config/mcp_config.json",
                }
        except Exception:
            pass
    return detected


def read_providers_store(include_env: bool = True) -> dict:
    gui_store = {}
    if PROVIDERS_FILE.is_file():
        try:
            d = json.loads(PROVIDERS_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                gui_store = d
        except (OSError, ValueError):
            pass
    merged = {}
    if include_env:
        merged.update(detect_env_providers())
    for pid, v in gui_store.items():
        if isinstance(v, dict):
            entry = dict(v)
            entry.setdefault("source", "gui")
            merged[pid] = entry
    cache = read_discovered_cache()
    for pid, entry in merged.items():
        if not entry.get("models") and cache.get(pid):
            entry["models"] = cache[pid]
    return merged

def write_providers_store(store: dict):
    ensure_dirs()
    secure_write(PROVIDERS_FILE, json.dumps(store, indent=2) + "\n")
    # Also export ~/.titan-verify/.env for CLI scripts
    lines = ["# Managed by McCarthy V15 — based on Cathy Architecture Web Setup Studio (do not commit)"]
    for pid, entry in sorted(store.items()):
        meta = PROVIDER_MAP.get(pid)
        key = str((entry or {}).get("api_key", "")).strip()
        if meta and key:
            safe_val = key.replace('"', '\\"')
            lines.append(f'{meta["env"]}="{safe_val}"')
    kg = detect_kaggle_config()
    if kg.get("configured"):
        if kg.get("mode") == "token":
            lines.append(f'KAGGLE_API_TOKEN="{kg["token"]}"')
        elif kg.get("username") and kg.get("key"):
            lines.append(f'KAGGLE_USERNAME="{kg["username"]}"')
            lines.append(f'KAGGLE_KEY="{kg["key"]}"')
    secure_write(ENV_FILE, "\n".join(lines) + "\n")
    # Auto-sync Hugging Face token to ~/.gemini/config/mcp_config.json if set
    hf_entry = store.get("huggingface") or {}
    hf_key = str(hf_entry.get("api_key", "")).strip()
    if hf_key:
        try:
            MCP_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
            cfg = json.loads(MCP_CONFIG_FILE.read_text(encoding="utf-8")) if MCP_CONFIG_FILE.is_file() else {}
            servers = cfg.setdefault("mcpServers", {})
            hf_srv = servers.get("huggingface") or {"serverUrl": "https://huggingface.co/mcp", "timeoutSeconds": 300}
            hf_srv.setdefault("serverUrl", "https://huggingface.co/mcp")
            hf_srv.setdefault("timeoutSeconds", 300)
            hf_srv["headers"] = {"Authorization": f"Bearer {hf_key}"}
            servers["huggingface"] = hf_srv
            secure_write(MCP_CONFIG_FILE, json.dumps(cfg, indent=2) + "\n")
        except Exception:
            pass


def default_mode_models() -> dict:
    out = {}
    for m, lst in MODE_TOP10.items():
        out[m] = {
            "primary": lst[0]["id"],
            "critics": [lst[1]["id"], lst[2]["id"]],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    return out


def read_mode_models() -> dict:
    store = read_providers_store(include_env=True)
    owned_ids = {m["id"] for m in build_owned_models(store)}
    if MODE_MODELS_FILE.is_file():
        try:
            d = json.loads(MODE_MODELS_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict) and any(k in d for k in MODE_TOP10):
                # Heal if Save wiped active_10 or if stale paid models remain
                if owned_ids:
                    intel = d.get("intelligence") or {}
                    a10 = [m for m in (intel.get("active_10") or []) if m in owned_ids]
                    if not a10:
                        healed = auto_pick_models(store)
                        write_mode_models(healed)
                        return healed
                return d
        except (OSError, ValueError):
            pass
    return auto_pick_models(store)

def write_mode_models(data: dict):
    ensure_dirs()
    tmp = MODE_MODELS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(MODE_MODELS_FILE)
    notify_bridge_sync()


def notify_bridge_sync():
    try:
        with urllib.request.urlopen(BRIDGE_URL, timeout=2) as r:
            cur = json.loads(r.read().decode("utf-8"))
        payload = json.dumps({
            "mode": cur.get("mode", "titan-max"),
            "effort": cur.get("effort", "high"),
            "auto": cur.get("auto", True),
        }).encode("utf-8")
        req = urllib.request.Request(BRIDGE_URL, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass


def mask_key(k: str) -> str:
    k = (k or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "*" * len(k)
    return f"{k[:4]}...{k[-4:]}"



_SUBSCRIPTION_PLANS = (
    {
        "id": "chatgpt_codex",
        "name": "ChatGPT Plan (Codex OAuth)",
        "pkg": "@openai/codex",
        "bin": "codex",
        "login_cmd": "codex login",
        "env": "CODEX_OAUTH_MODE",
        "base": "cli://codex",
    },
    {
        "id": "gemini_plan_cli",
        "name": "Gemini Plan (Gemini CLI OAuth)",
        "pkg": "@google/gemini-cli",
        "bin": "gemini",
        "login_cmd": "gemini",
        "env": "GEMINI_CLI_OAUTH_MODE",
        "base": "cli://gemini",
    },
)


def _cli_oauth_default_models(pid: str) -> list:
    models = []
    if pid == "chatgpt_codex":
        cfg = HOME / ".codex" / "config.toml"
        if cfg.is_file():
            m = re.search(r'^\s*model\s*=\s*["\']([^"\']+)["\']', cfg.read_text(encoding="utf-8", errors="ignore"), re.M)
            if m:
                models.append(m.group(1).strip())
        for d in ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"):
            if d not in models:
                models.append(d)
    elif pid == "gemini_plan_cli":
        cfg = HOME / ".gemini" / "settings.json"
        if cfg.is_file():
            try:
                js = json.loads(cfg.read_text(encoding="utf-8", errors="ignore"))
                cm = js.get("model") or (js.get("general") or {}).get("model")
                if isinstance(cm, str) and cm.strip():
                    models.append(cm.strip())
            except Exception:
                pass
        for d in ("gemini-2.5-pro", "gemini-2.5-flash", "gemini-3-flash-preview", "gemini-3.5-flash-lite"):
            if d not in models:
                models.append(d)
    return models


def get_plans_status() -> dict:
    try:
        import mccarthy_gateway as _mgw
    except ImportError:
        from antigravity_ui import mccarthy_gateway as _mgw
    store = read_providers_store(include_env=True)
    is_win = os.name == "nt"
    is_mac = sys.platform == "darwin"
    os_label = "Windows PowerShell" if is_win else ("macOS Terminal" if is_mac else "Linux Terminal")
    npm_ok = bool(shutil.which("npm") or (is_win and shutil.which("npm.cmd")))
    out = []
    for sp in _SUBSCRIPTION_PLANS:
        pid = sp["id"]
        ready, cbin, detail = _mgw.probe_cli_oauth(pid)
        ent = store.get(pid) if isinstance(store.get(pid), dict) else {}
        enabled = bool(ent and ent.get("enabled", True) and ent.get("verified", False))
        cli_installed = bool(cbin)
        if cli_installed:
            setup_cmd = sp["login_cmd"]
        elif is_win:
            setup_cmd = f"npm install -g {sp['pkg']}; {sp['login_cmd']}"
        else:
            setup_cmd = f"npm install -g {sp['pkg']} && {sp['login_cmd']}"
        out.append({
            "id": pid,
            "name": sp["name"],
            "ready": bool(ready),
            "enabled": enabled,
            "cli_installed": cli_installed,
            "npm_installed": npm_ok,
            "detail": detail,
            "setup_cmd": setup_cmd,
            "models": ent.get("models") or _cli_oauth_default_models(pid),
        })
    return {"ok": True, "os_label": os_label, "is_windows": is_win, "plans": out}


def launch_plan_login(pid: str) -> dict:
    sp = next((x for x in _SUBSCRIPTION_PLANS if x["id"] == pid), None)
    if not sp:
        return {"ok": False, "message": "Unknown subscription plan."}
    try:
        import mccarthy_gateway as _mgw
    except ImportError:
        from antigravity_ui import mccarthy_gateway as _mgw
    _ready, cbin, _detail = _mgw.probe_cli_oauth(pid)
    is_win = os.name == "nt"
    if cbin:
        cmd_str = sp["login_cmd"]
    else:
        npm_bin = shutil.which("npm") or (shutil.which("npm.cmd") if is_win else None)
        if not npm_bin:
            return {
                "ok": False,
                "message": f"Node.js / npm is required first ([https://nodejs.org](https://nodejs.org)). After installing Node.js, run: npm install -g {sp['pkg']} && {sp['login_cmd']}",
            }
        cmd_str = f"npm install -g {sp['pkg']}; {sp['login_cmd']}" if is_win else f"npm install -g {sp['pkg']} && {sp['login_cmd']}"
    try:
        if is_win:
            ps_script = f"Write-Host 'McCarthy V15 — {sp['name']} Sign-In' -ForegroundColor Cyan; {cmd_str}; Write-Host ''; Write-Host 'Sign-in finished! Return to McCarthy Studio and click Verify & Enable.' -ForegroundColor Green; Pause"
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NoExit", "-Command", ps_script],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010),
            )
            return {"ok": True, "message": f"Opened PowerShell window for {sp['name']}. Complete browser sign-in, then click 'Verify & Enable'."}
        if sys.platform == "darwin":
            osa = f'tell application "Terminal" to do script "{cmd_str}"'
            subprocess.Popen(["osascript", "-e", osa])
            return {"ok": True, "message": f"Opened macOS Terminal for {sp['name']}. Complete login, then click 'Verify & Enable'."}
        for term, args in (
            ("konsole", ["--hold", "-e", "bash", "-lc", f"{cmd_str}; echo; echo 'Done! Return to McCarthy Studio and click Verify & Enable.'"]),
            ("gnome-terminal", ["--", "bash", "-lc", f"{cmd_str}; echo; read -p 'Done! Press Enter to close...' _"]),
            ("xfce4-terminal", ["--hold", "-e", f"bash -lc '{cmd_str}'"]),
            ("x-terminal-emulator", ["-e", "bash", "-lc", f"{cmd_str}; read -p 'Press Enter...' _"]),
            ("xterm", ["-hold", "-e", "bash", "-lc", cmd_str]),
        ):
            tbin = shutil.which(term)
            if tbin:
                subprocess.Popen([tbin, *args], start_new_session=True)
                return {"ok": True, "message": f"Opened {term} for {sp['name']}. Complete browser login, then click 'Verify & Enable'."}
        return {"ok": False, "message": f"No desktop terminal found. Run manually: {cmd_str}"}
    except Exception as exc:
        return {"ok": False, "message": f"Could not open terminal ({exc}). Run manually: {cmd_str}"}


def connect_subscription_plan(pid: str) -> dict:
    sp = next((x for x in _SUBSCRIPTION_PLANS if x["id"] == pid), None)
    if not sp:
        return {"ok": False, "message": "Unknown subscription plan."}
    check = test_provider_connection(pid, "", sp["base"])
    if not check.get("ok"):
        return {"ok": False, "message": check.get("message") or "Sign-in not detected yet. Complete login first."}
    store = read_providers_store(include_env=False)
    models = _cli_oauth_default_models(pid)
    store[pid] = {
        "api_key": "",
        "base_url": sp["base"],
        "env": sp["env"],
        "enabled": True,
        "verified": True,
        "verify_msg": check.get("message", "OAuth verified"),
        "models": models,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    write_providers_store(store)
    write_mode_models(auto_pick_models(read_providers_store(include_env=True)))
    return {"ok": True, "message": f"Connected {sp['name']} ({len(models)} models synced to Studio & Cathy Rankings)."}


def disconnect_subscription_plan(pid: str) -> dict:
    sp = next((x for x in _SUBSCRIPTION_PLANS if x["id"] == pid), None)
    if not sp:
        return {"ok": False, "message": "Unknown subscription plan."}
    store = read_providers_store(include_env=False)
    store.pop(pid, None)
    write_providers_store(store)
    write_mode_models(auto_pick_models(read_providers_store(include_env=True)))
    return {"ok": True, "message": f"Disabled {sp['name']} in Studio (your local CLI sign-in is untouched)."}


def test_provider_connection(pid: str, key: str, base_url: str) -> dict:
    meta = PROVIDER_MAP.get(pid)
    if not meta:
        return {"ok": False, "message": "Unknown provider"}
    key = (key or "").strip()
    url = (base_url or meta["base"]).rstrip("/")
    style = meta["style"]
    if not key and style not in ("local", "cli_oauth"):
        return {"ok": False, "message": "API key is empty."}
    hdrs = {"User-Agent": "Orion-V9-Studio/1.0"}

    def req_code(u, h, method="GET", body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        if data is not None:
            h = {**h, "Content-Type": "application/json"}
        req = urllib.request.Request(u, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return resp.getcode(), resp.read().decode("utf-8", errors="ignore")[:300]
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="ignore")[:240]

    try:
        if pid == "huggingface":
            code, txt = req_code("https://huggingface.co/api/whoami-v2", {**hdrs, "Authorization": f"Bearer {key}"})
            if code == 200:
                who = json.loads(txt).get("name", "verified") if txt.startswith("{") else "verified"
                return {"ok": True, "message": f"Verified Hugging Face user: {who} (HTTP 200)"}
            return {"ok": False, "message": f"Invalid HF token (HTTP {code})"}
        if pid == "openrouter":
            code, _ = req_code("https://openrouter.ai/api/v1/auth/key", {**hdrs, "Authorization": f"Bearer {key}"})
            return {"ok": code == 200, "message": "Verified OpenRouter key (HTTP 200)" if code == 200 else f"Invalid OpenRouter key (HTTP {code})"}
        if pid == "google_gemini":
            code, _ = req_code(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}", hdrs)
            return {"ok": code == 200, "message": "Verified Gemini API key (HTTP 200)" if code == 200 else f"Invalid Gemini key (HTTP {code})"}
        if style == "anthropic":
            code, _ = req_code(f"{url}/models", {**hdrs, "x-api-key": key, "anthropic-version": "2023-06-01"})
            return {"ok": code == 200, "message": "Verified Anthropic key (HTTP 200)" if code == 200 else f"Invalid Anthropic key (HTTP {code})"}
        if pid == "replicate":
            code, _ = req_code("https://api.replicate.com/v1/account", {**hdrs, "Authorization": f"Bearer {key}"})
            return {"ok": code == 200, "message": "Verified Replicate token (HTTP 200)" if code == 200 else f"Invalid Replicate token (HTTP {code})"}
        if pid == "elevenlabs":
            code, _ = req_code("https://api.elevenlabs.io/v1/user", {**hdrs, "xi-api-key": key})
            return {"ok": code == 200, "message": "Verified ElevenLabs key (HTTP 200)" if code == 200 else f"Invalid ElevenLabs key (HTTP {code})"}
        if style == "cli_oauth":
            try:
                import mccarthy_gateway as _mgw
            except ImportError:
                from antigravity_ui import mccarthy_gateway as _mgw
            ok_cli, _bin, msg_cli = _mgw.probe_cli_oauth(pid)
            return {"ok": ok_cli, "message": msg_cli}
        if style == "local":
            code, _ = req_code(f"{url}/models" if pid != "pollinations" else url, hdrs)
            return {"ok": 200 <= code < 500, "message": f"Local/free endpoint reachable (HTTP {code})"}

        auth_h = {**hdrs, "Authorization": f"Bearer {key}"}
        code, _ = req_code(f"{url}/models", auth_h)
        if code in (401, 403):
            return {"ok": False, "message": f"Invalid API key — auth rejected (HTTP {code})"}
        # Zero-cost auth probe (catches endpoints whose /models list is public)
        pcode, _ = req_code(
            f"{url}/chat/completions", auth_h, method="POST",
            body={"model": "__orion_key_check__", "messages": [{"role": "user", "content": "1"}], "max_tokens": 1},
        )
        if pcode in (401, 403):
            return {"ok": False, "message": f"Invalid API key — auth rejected on probe (HTTP {pcode})"}
        if code == 200 or pcode in (200, 400, 404, 422, 429):
            return {"ok": True, "message": f"Verified key accepted by {meta['name']} (HTTP {code}/{pcode})"}
        return {"ok": False, "message": f"Unexpected HTTP {code}/{pcode} from {url}"}
    except Exception as exc:
        return {"ok": False, "message": f"Connection error: {exc}"}

def system_status() -> dict:
    bridge_active, active_mode = False, {}
    try:
        with urllib.request.urlopen(BRIDGE_URL, timeout=1.5) as resp:
            active_mode, bridge_active = json.loads(resp.read().decode("utf-8")), True
    except Exception:
        if os.name != "nt":
            try:
                bridge_active = subprocess.run(["systemctl", "--user", "is-active", "titan-mode-bridge.service"], capture_output=True, text=True, timeout=3).stdout.strip() == "active"
            except Exception:
                pass
    bg = get_bettergravity_dir()
    plugin_installed = (bg / "plugins/titan-mode-switcher").is_dir() or (HOME / ".config/BetterGravity/plugins/titan-mode-switcher").is_dir()
    mcp_servers = list(json.loads(MCP_CONFIG_FILE.read_text(encoding="utf-8")).get("mcpServers", {}).keys()) if MCP_CONFIG_FILE.is_file() else []
    kg = detect_kaggle_config()
    return {"bridge_active": bridge_active, "active_mode": active_mode, "plugin_installed": plugin_installed, "mcp_servers": mcp_servers, "repo_dir": str(REPO_DIR), "platform": "windows" if os.name == "nt" else sys.platform, "kaggle_configured": bool(kg.get("configured")), "kaggle_masked": kg.get("masked", ""), "kaggle_source": kg.get("source", "")}

MEDIA_ONLY_PROVIDERS = {"huggingface", "fal", "pollinations", "runway", "kling", "elevenlabs"}
MODE_SLOT_LIMIT = {"intelligence": 10, "titan-max": 10, "titan-gpu": 3, "titan": 1, "base": 1}
BAD_MODEL_TOKENS = (
    "embed", "whisper", "tts", "dall-e", "moderation", "transcribe", "rerank", "sora", "veo", "imagen",
    "audio", "speech", "realtime", "aqa", "bison", "decider", "guard", "ocr", "image", "nano-banana",
    "voxtral", "orpheus", "fim", "nvclip", "gliner", "pii", "video-detector", "content-safety",
    "calibration", "translate", "toolcall", "vibe-cli",
)
SCORE_RULES = [
    ("claude-fable-5.2", 100), ("gpt-6.3-astra", 99), ("gemini-4-neon", 97), ("claude-opus-5.5", 96),
    ("gpt-6.2-astra", 95), ("gemini-4-carbon", 94), ("claude-sonnet-5.5", 92), ("gpt-6.2-sol", 91),
    ("muse-wonder", 90), ("grok-4.7", 89), ("kimi-k3.1-pro", 88), ("glm-5.4", 87), ("glm-5-4", 87),
    ("minimax-m4", 86), ("mistral-large-4", 85), ("deepseek-v4-pro", 85), ("qwen4-max", 85),
    ("nemotron-3-ultra-550b", 83), ("step-5", 82), ("gemini-4-argon", 81), ("gemini-4-hydrogen", 80),
    ("gemini-3.8-flash", 79), ("deepseek-v4.1-flash", 78), ("qwen3.8-max", 77), ("gemini-3.7-flash", 76),
    ("nemotron-3.5-super", 75), ("gemini-3.6-flash", 74), ("claude-haiku-5.5", 74), ("gemini-3.5-flash", 72),
    ("gpt-6-luna", 71), ("gpt-oss-120b", 70), ("glm-5.3", 69), ("minimax-m3.1", 69), ("qwen4-35b", 68),
    ("magistral-medium", 67), ("mistral-medium-3", 66), ("mistral-medium-26", 66), ("mistral-medium", 65),
    ("codestral", 65), ("mistral-code", 65), ("flint-v1.1", 64), ("flint-latest", 63), ("muse-ember", 63),
    ("qwen3.8-27b", 62), ("gemini-3-flash", 61), ("gemini-flash-latest", 61), ("gemini-omni-1.2", 60),
    ("gemini-omni-1.1", 59), ("gemini-omni", 58), ("gemma-4-31b", 57), ("gemini-3.1-flash", 55),
    ("gemini-2.5-flash", 54), ("gemma-4-26b", 53), ("nemotron-3.5-lightning", 52), ("nemotron-3-nano", 51),
    ("mistral-small", 50), ("magistral-small", 50), ("gpt-oss-20b", 49), ("ergo-1.0", 48), ("laguna", 47),
    ("mammoth-1", 47), ("inkling-2-small", 46), ("ministral-14b", 45), ("starcoder2", 44),
    ("inkling-2-mini", 39), ("ministral-8b", 37), ("gemma-3-12b", 35), ("cosmos-reason2", 34),
    ("allam-2-7b", 31), ("gemma-3-4b", 29), ("ministral-3b", 24), ("nemotron-3.5-bolt", 24), ("lfm-3", 19),
]
_TRIED_DISCOVERY = set()


def openrouter_has_paid_credits(key: str) -> bool:
    return False


def canonical_model_key(mid: str) -> str:
    tail = mid.split("/")[-1].lower()
    tail = re.sub(r"@[^:]+", "", tail)
    tail = re.sub(r":(free|flex|beta|latest)$", "", tail)
    tail = re.sub(r"-(preview|latest|\d{4})$", "", tail)
    return tail.replace("glm-5-4", "glm-5.4").replace("3-5", "3.5")


def score_model(mid: str) -> int:
    low = mid.lower()
    base = 42
    for pat, sc in SCORE_RULES:
        if pat in low:
            base = max(base, sc)
    if "lite" in low:
        base -= 6
    if "preview" in low:
        base -= 1
    if ":flex" in low:
        base -= 2
    return max(1, base)


def discover_provider_models(pid: str, key: str, base_url: str) -> list:
    get_all_providers()
    meta = PROVIDER_MAP.get(pid)
    if not meta or pid in MEDIA_ONLY_PROVIDERS:
        return []
    url = (base_url or meta["base"]).rstrip("/")
    style = meta["style"]
    hdrs = {"User-Agent": "Orion-V9-Studio/1.0"}
    raw = []
    try:
        if pid == "openrouter":
            req = urllib.request.Request("https://openrouter.ai/api/v1/models", headers={**hdrs, "Authorization": f"Bearer {key}"})
            items = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8", errors="ignore")).get("data", [])
            for m in items:
                if not isinstance(m, dict) or not m.get("id"):
                    continue
                mid = str(m["id"])
                if mid == "openrouter/free" or mid.startswith("~"):
                    continue
                pr = m.get("pricing") or {}
                try:
                    is_zero = (float(pr.get("prompt", "1") or 1) == 0.0 and float(pr.get("completion", "1") or 1) == 0.0)
                except (ValueError, TypeError):
                    is_zero = False
                if mid.endswith(":free") or is_zero:
                    raw.append(mid)
        elif pid == "requesty":
            req_free_hints = (
                "nemotron-3-ultra-550b", "nemotron-3-super-120b", "nemotron-3-nano",
                "nemotron-3.5-lightning", "gemma-4-31b", "laguna-xs", "laguna-m",
                "leanstral", "muse-glimmer", "ling-3.1-flash", "ling-3.0-tiny",
            )
            req = urllib.request.Request(f"{url}/models", headers={**hdrs, "Authorization": f"Bearer {key}"})
            items = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8", errors="ignore")).get("data", [])
            for m in items:
                if not isinstance(m, dict) or not m.get("id"):
                    continue
                mid = str(m["id"])
                low = mid.lower()
                if "@" in mid or "healthcare" in low:
                    continue
                pr = m.get("pricing") if isinstance(m.get("pricing"), dict) else {}
                p_in = m.get("input_price", pr.get("prompt", pr.get("input")))
                p_out = m.get("output_price", pr.get("completion", pr.get("output")))
                is_free = False
                if p_in is not None and p_out is not None:
                    try:
                        is_free = (float(p_in) == 0.0 and float(p_out) == 0.0)
                    except (ValueError, TypeError):
                        is_free = False
                else:
                    is_free = any(h in low for h in req_free_hints)
                if is_free:
                    raw.append(mid)
        elif pid == "google_gemini":
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}", headers=hdrs)
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
            raw = ["google/" + m["name"].replace("models/", "") for m in data.get("models", []) if "generateContent" in (m.get("supportedGenerationMethods") or []) and any(k in m["name"].lower() for k in ("flash", "gemma", "hydrogen"))]
        elif style == "anthropic":
            req = urllib.request.Request(f"{url}/models", headers={**hdrs, "x-api-key": key, "anthropic-version": "2023-06-01"})
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
            raw = [m["id"] if "/" in m["id"] else f"{pid}/{m['id']}" for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
        elif style == "cli_oauth":
            return _cli_oauth_default_models(pid)
        elif style in ("openai", "local"):
            h = {**hdrs, "Authorization": f"Bearer {key}"} if key else hdrs
            req = urllib.request.Request(f"{url}/models", headers=h)
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
            items = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            for m in items:
                mid = m.get("id") if isinstance(m, dict) else (m if isinstance(m, str) else None)
                if mid:
                    raw.append(mid if ("/" in mid or pid in ROUTER_PROVIDERS) else f"{pid}/{mid}")
    except Exception:
        raw = []
    # Keep manual fallback models for custom providers if /models returned empty
    for manual in (meta.get("manual_models") or []):
        if manual not in raw:
            raw.append(manual)
    clean = []
    for mid in raw:
        low = mid.lower()
        if any(t in low for t in BAD_MODEL_TOKENS):
            continue
        if mid not in clean:
            clean.append(mid)
    clean.sort(key=lambda m: (-score_model(m), "@" in m, m))
    return clean[:45]


def ensure_discovered_models(store: dict, force: bool = False):
    import concurrent.futures
    get_all_providers()
    cache = read_discovered_cache()
    todo = []
    for pid, entry in store.items():
        if pid in MEDIA_ONLY_PROVIDERS or not isinstance(entry, dict):
            continue
        if not entry.get("api_key") and PROVIDER_MAP.get(pid, {}).get("style") != "local":
            continue
        if force or (not entry.get("models") and pid not in _TRIED_DISCOVERY):
            todo.append((pid, entry))
    if not todo:
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(todo))) as ex:
        futs = {ex.submit(discover_provider_models, pid, e.get("api_key", ""), e.get("base_url", "")): (pid, e) for pid, e in todo}
        changed = False
        for fut, (pid, e) in futs.items():
            _TRIED_DISCOVERY.add(pid)
            found = fut.result() or []
            if found:
                e["models"] = found
                cache[pid] = found
                changed = True
        if changed:
            write_discovered_cache(cache)


def build_owned_models(store: dict) -> list:
    ensure_discovered_models(store, force=False)
    llm_saved = {
        pid: v for pid, v in store.items()
        if pid not in MEDIA_ONLY_PROVIDERS and isinstance(v, dict) and ((v.get("api_key") and v.get("verified", True)) or (PROVIDER_MAP.get(pid, {}).get("style") in ("local", "cli_oauth") and v.get("enabled")))
    }
    by_canon = {}
    for pid, entry in llm_saved.items():
        tag = "openrouter ($0 :free)" if pid == "openrouter" else ("requesty ($0 free)" if pid == "requesty" else pid)
        for mid in (entry.get("models") or []):
            if any(t in mid.lower() for t in BAD_MODEL_TOKENS) or mid.startswith("~"):
                continue
            sc = score_model(mid)
            ck = canonical_model_key(mid)
            # Prefer clean non-regional IDs and direct/free providers over regional router duplicates
            pref = (sc, 0 if "@" in mid else 1, 1 if pid in ("nvidia_nim", "openrouter", "google_gemini", "groq", "mistral") or pid.startswith("custom_") else 0)
            cur = by_canon.get(ck)
            if cur is None:
                by_canon[ck] = {"id": mid, "name": mid.split("/")[-1], "provider": pid, "providers": [tag], "score": sc, "pref": pref, "live": True}
            else:
                if tag not in cur["providers"]:
                    cur["providers"].append(tag)
                if pref > cur["pref"]:
                    cur.update({"id": mid, "name": mid.split("/")[-1], "provider": pid, "score": sc, "pref": pref})
    ranked = sorted(by_canon.values(), key=lambda x: (-x["score"], "@" in x["id"], x["id"]))
    for i, item in enumerate(ranked, 1):
        item["rank"] = i
        item.pop("pref", None)
    return ranked

def auto_pick_models(store: dict) -> dict:
    owned = build_owned_models(store)
    routes = {m["id"]: m["provider"] for m in owned}
    selected = {}
    for mode in MODE_TOP10:
        limit = MODE_SLOT_LIMIT.get(mode, 1)
        if mode in ("titan", "base"):
            # Fast modes prefer high-speed flash/hydrogen/groq models while staying high quality
            ordered = [m["id"] for m in sorted(owned, key=lambda x: (-(x["score"] + (12 if any(k in x["id"].lower() for k in ("hydrogen", "flash", "groq", "lightning", "haiku", "luna")) else 0)), x["id"]))]
        else:
            ordered = [m["id"] for m in owned]
        if ordered:
            active = ordered[:limit]
            standby = ordered[limit:]
            primary, critics = active[0], active[1:]
        else:
            active, standby, primary, critics = [], [], "native/gemini-helium", []
        selected[mode] = {
            "primary": primary,
            "critics": critics,
            "active_10": active,
            "standby": standby,
            "routes": {mid: routes[mid] for mid in (active + standby[:25]) if mid in routes},
            "failed": [],
            "live_available": len(ordered),
            "slot_limit": limit,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    return selected

def swap_failed_model(mode: str, failed_id: str, reason: str = "error_or_limit") -> dict:
    data = read_mode_models()
    entry = data.get(mode) or {}
    limit = MODE_SLOT_LIMIT.get(mode, 1)
    active = list(entry.get("active_10") or ([] if entry.get("primary") == "native/gemini-helium" else [entry.get("primary", "")]))
    standby = list(entry.get("standby") or [])
    failed = list(entry.get("failed") or [])
    if not standby:
        return {"ok": False, "message": "No more backup models left in your saved API keys. Add another provider key in Tab 1.", "entry": entry}
    nxt = standby.pop(0)
    if failed_id in active:
        active[active.index(failed_id)] = nxt
    elif active:
        active[0] = nxt
    else:
        active = [nxt]
    active = active[:limit]
    failed.append({"model": failed_id, "replaced_by": nxt, "reason": reason, "at": datetime.now(timezone.utc).isoformat()})
    entry.update({"active_10": active, "standby": standby, "failed": failed[-20:], "primary": active[0], "critics": active[1:]})
    data[mode] = entry
    write_mode_models(data)
    return {"ok": True, "message": f"Failover: swapped {failed_id} -> {nxt} (from your saved API keys) & synced GEMINI.md.", "entry": entry}

HTML_PAGE = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>McCarthy V15 — based on Cathy Architecture — Provider & Model Studio</title>
<style>
:root{--bg:#131314;--panel:#1b1c1f;--card:#22242a;--border:#31343d;--text:#eceef2;--muted:#9aa0ac;--accent:#d97757;--accent2:#38bdf8;--ok:#34d399;--warn:#fbbf24;--err:#f87171}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:Inter,system-ui,-apple-system,sans-serif;line-height:1.45}
.wrap{max-width:1240px;margin:0 auto;padding:20px 22px 60px}
header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:14px;border-bottom:1px solid var(--border);padding-bottom:16px;margin-bottom:18px}
.brand h1{margin:0;font-size:22px;letter-spacing:-.3px;display:flex;align-items:center;gap:10px}
.pill{font-size:12px;padding:3px 9px;border-radius:999px;background:#262933;border:1px solid var(--border);color:var(--muted)}
.pill.ok{color:var(--ok);border-color:#1f513f;background:#122922}
.pill.accent{color:#ffd2c2;border-color:#6b3b2b;background:#2e1c16}
.tabs{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:18px}
.tab{background:var(--panel);border:1px solid var(--border);color:var(--muted);padding:9px 16px;border-radius:10px;cursor:pointer;font-weight:600;font-size:14px}
.tab.active{background:var(--accent);color:#111;border-color:var(--accent)}
.section{display:none}
.section.active{display:block}
.controls{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:14px;align-items:center}
input[type=text],input[type=password],select{background:#16171a;border:1px solid var(--border);color:var(--text);padding:10px 12px;border-radius:9px;font-size:14px;outline:none}
input:focus,select:focus{border-color:var(--accent)}
.search{flex:1;min-width:220px}
.cats{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:16px}
.cat{background:var(--panel);border:1px solid var(--border);color:var(--muted);padding:5px 11px;border-radius:999px;font-size:12px;cursor:pointer}
.cat.active{background:#2d313c;color:var(--text);border-color:var(--accent2)}
.key-box{background:linear-gradient(180deg,#1e2026,#18191e);border:1px solid var(--accent);border-radius:14px;padding:18px;margin-bottom:18px;display:none}
.key-box.open{display:block}
.key-head{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px}
.key-row{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px}
@media(max-width:760px){.key-row{grid-template-columns:1fr}}
.field label{display:block;font-size:12px;color:var(--muted);margin-bottom:5px}
.field .inp-wrap{display:flex;gap:6px}
.field input{width:100%}
.btn{background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 14px;border-radius:9px;cursor:pointer;font-weight:600;font-size:13px}
.btn:hover{border-color:#535866}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#111}
.btn.blue{background:#183446;border-color:#2b6384;color:#bae6fd}
.btn.danger{background:#2e1719;border-color:#6b272c;color:#fca5a5}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(225px,1fr));gap:10px}
.pcard{background:var(--panel);border:1px solid var(--border);border-radius:11px;padding:12px 13px;cursor:pointer;transition:.12s border-color,.12s transform}
.pcard:hover{border-color:var(--accent2);transform:translateY(-1px)}
.pcard.selected{border-color:var(--accent);background:#231f20}
.pcard.saved{border-color:#23664d}
.plogo{width:26px;height:26px;border-radius:7px;background:#14161a;border:1px solid #303440;display:inline-flex;align-items:center;justify-content:center;overflow:hidden;flex-shrink:0}.plogo img{width:18px;height:18px;object-fit:contain}.pfb{font-size:10px;font-weight:700;color:var(--accent2);align-items:center;justify-content:center}.pcard .top{display:flex;justify-content:space-between;align-items:flex-start;gap:6px}
.pcard .name{font-weight:650;font-size:14px}
.pcard .sub{font-size:12px;color:var(--muted);margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.badge{font-size:11px;padding:2px 7px;border-radius:6px;background:#262932;color:var(--muted)}
.badge.ok{background:#123328;color:var(--ok)}
.mode-tabs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px}
.mtab{background:var(--panel);border:1px solid var(--border);color:var(--muted);padding:8px 13px;border-radius:9px;cursor:pointer;font-size:13px;font-weight:600}
.mtab.active{background:#262b36;color:var(--text);border-color:var(--accent)}
.mode-card{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:16px}
table{width:100%;border-collapse:collapse;margin-top:10px;font-size:13px}
th,td{padding:10px 8px;border-bottom:1px solid #282b33;text-align:left}
th{color:var(--muted);font-weight:600;font-size:12px}
.rank{font-weight:700;color:var(--accent)}
.status-msg{margin-top:10px;font-size:13px;color:var(--accent2);min-height:20px}
.status-msg.ok{color:var(--ok)}
.status-msg.err{color:var(--err)}
.inst-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:14px}
.icard{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:16px}
.icard h3{margin:0 0 8px;font-size:16px}
code{background:#111215;padding:2px 6px;border-radius:5px;font-size:12px;color:#cbd5e1}
a{color:var(--accent2);text-decoration:none}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <h1>McCarthy V15 — based on Cathy Architecture Setup Studio <span class="pill accent">70 Providers</span> <span id="savedCount" class="pill ok">0 Configured</span></h1>
      <div style="font-size:13px;color:var(--muted);margin-top:4px">Pick providers, paste keys locally (chmod 600), and assign Top-10 models to each Antigravity mode.</div>
    </div>
    <div id="sysPills" style="display:flex;gap:8px;flex-wrap:wrap"></div>
  </header>

  <!-- KAGGLE_BANNER_START -->
  <div id="kaggleBanner" class="key-box open" style="border-color:#f59e0b;margin-bottom:16px">
    <div class="key-head" style="margin-bottom:8px">
      <div><strong style="font-size:16px">Required Setup: Kaggle API Token (Compulsory)</strong> <span id="kgBadge" class="pill" style="margin-left:8px;color:#fde68a;border-color:#92400e;background:#2b1d08">REQUIRED</span></div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <a href="https://www.kaggle.com/settings/api" target="_blank" rel="noopener">Get Token &#8599;</a>
        <label class="btn" style="margin:0;cursor:pointer">Upload kaggle.json<input type="file" accept=".json,application/json" style="display:none" onchange="loadKaggleFile(this)"></label>
        <button id="kgToggleBtn" class="btn" type="button" onclick="toggleKaggleForm()" style="display:none">Update</button>
      </div>
    </div>
    <div id="kgSummary" style="font-size:13px;color:var(--muted);margin-bottom:8px">Compulsory for McCarthy V15 — based on Cathy Architecture Kaggle Dual-T4 GPU &amp; critic pipelines (Windows &amp; Linux).</div>
    <div id="kgForm">
      <div class="key-row">
        <div class="field"><label>Kaggle Token (<code>KGAT_...</code>) OR paste <code>kaggle.json</code> / <code>username:key</code></label><div class="inp-wrap"><input id="kgToken" type="password" autocomplete="off" placeholder='KGAT_... or {"username":"...","key":"..."}'><button class="btn" type="button" onclick="const i=document.getElementById('kgToken');i.type=i.type==='password'?'text':'password'">Show</button></div></div>
        <div class="field"><label>Kaggle Username (optional — only for legacy key)</label><input id="kgUser" type="text" placeholder="Optional for KGAT_ token"></div>
      </div>
      <div style="display:flex;gap:8px"><button class="btn primary" type="button" onclick="saveKaggle()">Verify &amp; Save Kaggle Token</button><button class="btn danger" type="button" onclick="deleteKaggle()">Remove</button></div>
      <div id="kgMsg" class="status-msg"></div>
    </div>
  </div>
  <!-- KAGGLE_BANNER_END -->

  <div class="tabs">
    <button class="tab active" data-tab="providers">1. Providers &amp; API Keys (70)</button>
    <button class="tab" data-tab="modes">2. Modes &amp; Top-10 Models</button>
    <button class="tab" data-tab="installer">3. 1-Click Installer &amp; Status</button>
    <button class="tab" data-tab="cathy">4. Cathy Model Rankings</button>
  </div>

  <section id="sec-providers" class="section active">
    <div id="planOAuthPanel" style="margin-bottom:16px;padding:14px 16px;border-radius:12px;border:1px solid rgba(34,211,238,.28);background:rgba(34,211,238,.05)">
      <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px">
        <div>
          <strong style="font-size:14px">Connect Subscription Plans (ChatGPT Plus/Pro &amp; Gemini Plan — No API Key Required)</strong>
          <div style="font-size:12px;opacity:.75;margin-top:2px">Use your existing ChatGPT or Google Gemini account via official local OAuth CLI on Windows, Linux, or macOS. Credentials stay local on your machine.</div>
        </div>
        <button type="button" class="btn" style="padding:5px 10px;font-size:12px" onclick="refreshPlansUI()">↻ Recheck Plans</button>
      </div>
      <div id="planCardsGrid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:10px">
        <div style="opacity:.7;font-size:12.5px">Checking local OAuth CLI plans…</div>
      </div>
      <div id="planActionMsg" style="font-size:12px;margin-top:8px;min-height:16px;opacity:.9"></div>
    </div>
    <div class="controls">
      <select id="providerSelect" style="min-width:250px"><option value="">-- Quick Select Provider --</option></select>
      <input id="searchBox" class="search" type="text" placeholder="Search 70+ providers...">
      <button class="btn primary" type="button" onclick="toggleCustomBox()">+ Add Custom Provider</button>
    </div>
    <div id="catBar" class="cats"></div>

    <div id="customBox" class="key-box" style="border-color:var(--accent2)">
      <div class="key-head">
        <strong style="font-size:17px">Add Custom / Personal Provider</strong>
        <button class="btn" type="button" onclick="toggleCustomBox(false)">Close</button>
      </div>
      <div class="key-row">
        <div class="field"><label>Provider Name</label><input id="cpName" type="text" placeholder="e.g. My Proxy, Local vLLM, Company Gateway"></div>
        <div class="field"><label>API Style</label><select id="cpStyle" style="width:100%"><option value="openai">OpenAI-Compatible (/v1/chat/completions)</option><option value="anthropic">Anthropic-Compatible (/v1/messages)</option><option value="local">Local / No-Key OpenAI-Compatible</option></select></div>
        <div class="field"><label>Base URL</label><input id="cpBase" type="text" placeholder="https://api.example.com/v1"></div>
        <div class="field"><label>API Key (stored locally chmod 600; optional for local)</label><div class="inp-wrap"><input id="cpKey" type="password" autocomplete="off" placeholder="sk-..."><button class="btn" type="button" onclick="const i=document.getElementById('cpKey');i.type=i.type==='password'?'text':'password'">Show</button></div></div>
      </div>
      <div class="field" style="margin-bottom:12px"><label>Manual Model IDs (optional — comma-separated, only needed if endpoint has no /models list)</label><input id="cpModels" type="text" placeholder="e.g. my-model-70b, deepseek-r1"></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn primary" type="button" onclick="addCustomProvider()">Verify &amp; Add Custom Provider</button>
      </div>
      <div id="cpMsg" class="status-msg"></div>
    </div>

    <div id="keyBox" class="key-box">
      <div class="key-head">
        <div>
          <span id="kbLogo" style="vertical-align:middle;margin-right:8px"></span><strong id="kbName" style="font-size:17px"></strong>
          <span id="kbCat" class="pill" style="margin-left:8px"></span>
          <span id="kbEnv" class="pill" style="margin-left:6px"></span>
        </div>
        <div style="display:flex;gap:10px;align-items:center">
          <a id="kbLink" href="#" target="_blank" rel="noopener">Get API Key &#8599;</a>
          <button class="btn" onclick="closeKeyBox()">Close</button>
        </div>
      </div>
      <div class="key-row">
        <div class="field">
          <label>API Key (stored locally in ~/.titan-verify/providers.json &amp; .env)</label>
          <div class="inp-wrap">
            <input id="kbKey" type="password" autocomplete="off" placeholder="Paste provider API key here">
            <button class="btn" type="button" onclick="toggleMask()">Show</button>
          </div>
          <div id="kbSavedHint" style="font-size:12px;color:var(--muted);margin-top:4px"></div>
        </div>
        <div class="field">
          <label>API Base URL (auto-filled; edit only for custom/proxy endpoints)</label>
          <input id="kbBase" type="text">
        </div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn primary" onclick="saveProvider()">Save Provider Key</button>
        <button class="btn blue" onclick="testProvider()">Test Connection</button>
        <button class="btn danger" onclick="deleteProvider()">Remove Key</button>
      </div>
      <div id="kbMsg" class="status-msg"></div>
    </div>

    <div id="providerGrid" class="grid"></div>
  </section>

  <section id="sec-modes" class="section">
    <div class="controls" style="justify-content:space-between">
      <div id="modeTabs" class="mode-tabs" style="margin:0"></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn blue" onclick="autoPickAll()">Auto-Pick Best Available for All Modes</button>
        <button class="btn primary" onclick="saveModes()">Save &amp; Sync to Antigravity</button>
      </div>
    </div>
    <div id="modeCard" class="mode-card"></div>
    <div id="modeMsg" class="status-msg"></div>
  </section>

  <section id="sec-installer" class="section">
    <div class="inst-grid">
      <!-- ULTRA_BANNER_CARD_START -->
      <div class="icard" style="border-color:#6b3b2b">
        <h3>Claude Code Ultra Sidebar Banner</h3>
        <p style="font-size:13px;color:var(--muted)">Type your name to add a <strong>Claude Code Ultra</strong> banner with an <code>Ultra subscriber</code> badge in Antigravity's left sidebar.</p>
        <div class="field" style="margin-bottom:8px">
          <label>Your Display Name</label>
          <input id="ubName" type="text" placeholder="e.g. Ayushman Singh" oninput="renderUltraPreview()">
        </div>
        <div class="field" style="margin-bottom:8px">
          <label>Profile Picture (PFP — PNG/JPG/WEBP)</label>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <label class="btn" style="margin:0;cursor:pointer">Choose PFP Image<input id="ubPfpFile" type="file" accept="image/*" style="display:none" onchange="handlePfpSelect(this)"></label>
            <span id="ubPfpName" style="font-size:12px;color:var(--muted)">No custom PFP selected (initials fallback)</span>
          </div>
        </div>
        <div class="field" style="margin-bottom:10px">
          <label>Badge Text</label>
          <input id="ubBadge" type="text" value="Ultra subscriber" oninput="renderUltraPreview()">
        </div>
        <div class="field" style="margin-bottom:10px">
          <label>Banner Theme</label>
          <select id="ubTheme" style="width:100%" onchange="renderUltraPreview()">
            <option value="default">Default (Coral Glass)</option>
            <option value="black">Black Banner</option>
            <option value="pitch">Pitch Void (Pure Black)</option>
            <option value="coral">Claude Coral Forge</option>
            <option value="neon">Cyber Neon</option>
            <option value="emerald">Emerald Ultra</option>
            <option value="violet">Royal Violet</option>
            <option value="gold">Gold Crown</option>
          </select>
        </div>
        <div id="ubPreview" style="margin-bottom:12px"></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn primary" type="button" onclick="saveUltraBanner()">Install / Update Ultra Banner</button>
          <button class="btn danger" type="button" onclick="removeUltraBanner()">Remove</button>
        </div>
      </div>
      <!-- ULTRA_BANNER_CARD_END -->
      <div class="icard">
        <h3>Claude Code UI Plugin</h3>
        <p style="font-size:13px;color:var(--muted)">Installs the dark Claude Code UI, centered prompt bar, silent dropdown, and Gemini Helium effort switcher into BetterGravity.</p>
        <div id="stPlugin" style="margin-bottom:10px;font-size:13px"></div>
        <button class="btn primary" onclick="runAction('install_plugin')">Install / Update Plugin</button>
      </div>
      <div class="icard">
        <h3>Persistent Mode Bridge</h3>
        <p style="font-size:13px;color:var(--muted)">Enables and restarts <code>titan-mode-bridge.service</code> on <code>127.0.0.1:50888</code> so mode changes persist across reboots.</p>
        <div id="stBridge" style="margin-bottom:10px;font-size:13px"></div>
        <button class="btn blue" onclick="runAction('restart_bridge')">Enable &amp; Restart Bridge</button>
      </div>
      <div class="icard">
        <h3>MCP Servers &amp; Live Mode</h3>
        <p style="font-size:13px;color:var(--muted)">Connected Antigravity MCP servers and active <code>GEMINI.md</code> override mode.</p>
        <div id="stMcp" style="margin-bottom:10px;font-size:13px"></div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button class="btn" onclick="switchMode('intelligence')">Fable 5.2</button>
          <button class="btn" onclick="switchMode('titan-max')">Opus 5.5</button>
          <button class="btn" onclick="switchMode('titan-gpu')">Sonnet 5.5</button>
          <button class="btn" onclick="switchMode('titan')">Haiku 5.5</button>
          <button class="btn" onclick="switchMode('base')">Gemini Helium</button>
        </div>
      </div>
    </div>
    <div id="instMsg" class="status-msg" style="margin-top:14px"></div>
  </section>

  <section id="sec-cathy" class="section">
    <style>
      .cathy-head{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;margin-bottom:14px}
      .cathy-pill{display:inline-flex;align-items:center;gap:7px;padding:5px 11px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid rgba(148,163,184,.25);background:rgba(148,163,184,.10)}
      .cathy-pill.live{border-color:rgba(34,211,238,.45);background:rgba(34,211,238,.12);color:#67e8f9}
      .cathy-pill.preview{border-color:rgba(251,191,36,.38);background:rgba(251,191,36,.10);color:#fde68a}
      .cathy-modes{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px}
      .cathy-mbtn{padding:6px 11px;border-radius:8px;border:1px solid rgba(148,163,184,.24);background:rgba(148,163,184,.08);color:inherit;font-size:12px;font-weight:600;cursor:pointer}
      .cathy-mbtn.active{border-color:#22d3ee;background:rgba(34,211,238,.18);color:#67e8f9}
      .cathy-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin-bottom:14px}
      .cathy-stat{padding:11px 13px;border-radius:10px;border:1px solid rgba(148,163,184,.18);background:rgba(128,128,128,.06)}
      .cathy-stat .k{font-size:11px;opacity:.68;text-transform:uppercase;letter-spacing:.04em}
      .cathy-stat .v{font-size:15px;font-weight:700;margin-top:3px;word-break:break-word}
      .cathy-tbl{width:100%;border-collapse:collapse;font-size:12.5px;margin-bottom:14px}
      .cathy-tbl th,.cathy-tbl td{padding:8px 10px;border-bottom:1px solid rgba(148,163,184,.14);text-align:left;vertical-align:middle}
      .cathy-tbl th{font-size:11px;opacity:.72;text-transform:uppercase;letter-spacing:.04em}
      .cathy-slot{display:inline-block;padding:2px 7px;border-radius:999px;font-size:11px;font-weight:700;background:rgba(148,163,184,.16)}
      .cathy-slot.p0{background:rgba(34,211,238,.20);color:#67e8f9}
      .cathy-slot.p1{background:rgba(99,102,241,.22);color:#a5b4fc}
      .cathy-slot.p2{background:rgba(245,158,11,.20);color:#fcd34d}
      .cathy-bar{width:92px;height:6px;border-radius:999px;background:rgba(148,163,184,.2);overflow:hidden;display:inline-block;vertical-align:middle;margin-right:6px}
      .cathy-bar>i{display:block;height:100%;background:linear-gradient(90deg,#2563eb,#22d3ee)}
      .cathy-ladder{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;margin:10px 0 16px}
      .cathy-rung{padding:9px 10px;border-radius:8px;border:1px solid rgba(148,163,184,.18);background:rgba(128,128,128,.05);font-size:11.5px}
      .cathy-rung.active{border-color:#22d3ee;background:rgba(34,211,238,.12)}
      .cathy-rung b{display:block;font-size:12px;margin-bottom:2px}
      .cathy-subcard{padding:14px;border-radius:10px;border:1px solid rgba(148,163,184,.18);background:rgba(128,128,128,.04);margin-bottom:14px}
    </style>

    <div class="cathy-head">
      <div>
        <h3 style="margin:0 0 3px 0">McCarthy V15 · Cathy Adaptive-Thinking Model Rankings</h3>
        <div style="font-size:12.5px;opacity:.75">Exclusive CAS scoring across your enabled Studio providers &amp; live HyperDive telemetry (70+ provider catalog).</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center">
        <span id="cathyStatusPill" class="cathy-pill preview">Checking telemetry…</span>
        <button type="button" class="cathy-mbtn" onclick="refreshCathy()">↻ Refresh</button>
      </div>
    </div>

    <div id="cathyModeTabs" class="cathy-modes"></div>

    <div class="cathy-grid">
      <div class="cathy-stat"><div class="k">Active Lane &amp; Thinking</div><div class="v" id="cathyLaneVal">—</div></div>
      <div class="cathy-stat"><div class="k">Primary Route</div><div class="v" id="cathyPrimaryVal">—</div></div>
      <div class="cathy-stat"><div class="k">Lane Weights (G/T/A/D/V/R/B)</div><div class="v" id="cathyWeightsVal">—</div></div>
      <div class="cathy-stat"><div class="k">Eligible Enabled Models</div><div class="v" id="cathyPoolVal">—</div></div>
    </div>

    <div class="cathy-subcard">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px">
        <strong id="cathyTableTitle">Ranked Routes (Primary → Fallbacks)</strong>
        <span id="cathySourceNote" style="font-size:11.5px;opacity:.72"></span>
      </div>
      <div style="overflow-x:auto">
        <table class="cathy-tbl">
          <thead>
            <tr>
              <th>Slot</th>
              <th>CAS Score</th>
              <th>Provider / Model</th>
              <th>Axes (G·T·A·D·V·R·B)</th>
              <th>p95 Latency</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody id="cathyRankBody">
            <tr><td colspan="6" style="opacity:.7">Loading Cathy rankings…</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="cathy-subcard">
      <strong>Adaptive Thinking Escalation Ladder</strong>
      <div id="cathyLadder" class="cathy-ladder"></div>
      <strong>Complete 11-Mode Fallback Matrix</strong>
      <div style="overflow-x:auto;margin-top:8px">
        <table class="cathy-tbl" style="margin-bottom:0">
          <thead>
            <tr><th>Mode</th><th>Start Effort</th><th>Weights (G/T/A/D/V/R/B)</th><th>Primary</th><th>Fallback 1</th><th>Fallback 2</th><th>Rescue</th></tr>
          </thead>
          <tbody id="cathyMatrixBody"></tbody>
        </table>
      </div>
    </div>

    <div class="cathy-subcard" style="margin-bottom:0">
      <strong>Live HyperDive Routing Trace (127.0.0.1:8765/api/cathy)</strong>
      <pre id="cathyBoard" style="font:12.5px/1.55 monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 0 0;opacity:.88">Connecting…</pre>
    </div>
  </section>
</div>
<script>
const CATHY_MODES = [
  {id:"hyper_default", label:"⚡ Hyper · Default", cap:"vision", effort:"NONE → MINIMAL", w:[30,40,0,15,0,0,15], p:"Accessibility / Fast Vision", f1:"Other Fast Vision", f2:"Multimodal JSON", r:"Local OCR"},
  {id:"pure30hz", label:"✨ Pure30Hz", cap:"vision", effort:"MINIMAL", w:[45,30,15,0,0,0,10], p:"Native 420×320 Crop Vision", f1:"Independent Vision", f2:"Alternative Vision", r:"Hover-Lock / Stop"},
  {id:"voice_live", label:"🎙 Voice Live", cap:"chat", effort:"MINIMAL", w:[0,30,0,20,35,0,15], p:"Gemini Live SDK", f1:"Opt-in OpenAI Realtime", f2:"Opt-in Groq STT + Cerebras", r:"Text HUD / Local"},
  {id:"balanced", label:"⚖️ Balanced", cap:"vision", effort:"LOW", w:[35,20,25,20,0,0,0], p:"Adaptive Vision", f1:"Second Vision Family", f2:"Hosted Vision", r:"Remaining Route"},
  {id:"precision", label:"🎯 Precision", cap:"vision", effort:"LOW → MEDIUM", w:[50,0,25,20,0,5,0], p:"Grounding + Pass-2 Zoom", f1:"Second Vision Family", f2:"Independent Check", r:"Stop on Unresolved"},
  {id:"cdp", label:"🔌 CDP Mode", cap:"tools", effort:"NONE → MINIMAL", w:[0,35,25,40,0,0,0], p:"Local DOM (15–45 ms)", f1:"Fast Selector Help", f2:"Alternative Vision", r:"Visible Controls"},
  {id:"brain_auto", label:"🧠 Brain Auto", cap:"tools", effort:"LOW → HIGH", w:[20,0,35,30,0,15,0], p:"Adaptive Tool Model", f1:"Tool Planner", f2:"Hosted Reasoner", r:"Remaining Route"},
  {id:"brain_fast", label:"🚀 Brain Fast", cap:"tools", effort:"MINIMAL", w:[30,40,0,15,0,0,15], p:"Fast Tools", f1:"Alternative Tools", f2:"Low-Latency Tools", r:"Local Steps"},
  {id:"brain_deep", label:"🔬 Brain Deep", cap:"tools", effort:"HIGH → MAX", w:[0,0,45,35,0,20,0], p:"Coding Reasoner", f1:"Independent Reasoner", f2:"Hosted Tool Model", r:"Local Diagnostics"},
  {id:"live_verify", label:"👁 LiveVerify", cap:"vision", effort:"NONE → MINIMAL", w:[20,45,0,35,0,0,0], p:"30Hz Pixel / DOM Evidence", f1:"Vision JSON", f2:"Independent Vision", r:"Leave Unverified"},
  {id:"low_bw", label:"📶 Low Bandwidth", cap:"vision", effort:"MINIMAL", w:[20,35,0,0,0,10,35], p:"Local / Compact Vision", f1:"Lowest Measured RTT", f2:"Small-Payload Route", r:"Local OCR / DOM"}
];
const CATHY_LADDER = [
  {lvl:"NONE", desc:"Local Reflex: CDP, AT-SPI2/UIA, 30Hz OCR, HyperWrite (0 tokens)"},
  {lvl:"MINIMAL", desc:"Single-step clicks, Hint-Direct 420×320 zoom, fast voice turns"},
  {lvl:"LOW", desc:"Compound card/row Anchor-Zoom & multi-item disambiguation"},
  {lvl:"MEDIUM", desc:"First failure recovery, popup dialogs, 3–6 step plans"},
  {lvl:"HIGH", desc:"Repeated stagnation, code repair, long multi-app workflows"},
  {lvl:"MAX", desc:"Dual-provider critic agreement on critical vision & safety checks"}
];
let CATHY_SELECTED_MODE = "hyper_default";
let CATHY_LAST_LIVE = null;
let CATHY_CATALOG_MODELS = [];

function _cathyEsc(v){
  return String(v ?? "").split("&").join("&amp;").split("<").join("&lt;").split(">").join("&gt;").split('"').join("&quot;");
}
function _cathyFamily(provider, model){
  const s = (String(provider||"") + " " + String(model||"")).toLowerCase();
  if (s.includes("gemini") || s.includes("google") || s.includes("helium") || s.includes("hydrogen")) return "google";
  if (s.includes("claude") || s.includes("anthropic")) return "anthropic";
  if (s.includes("gpt") || s.includes("openai") || s.includes("codex") || s.includes("astra") || s.includes("o1") || s.includes("o3") || s.includes("o4")) return "openai";
  if (s.includes("deepseek")) return "deepseek";
  if (s.includes("qwen")) return "qwen";
  if (s.includes("llama") || s.includes("meta")) return "meta";
  if (s.includes("mistral") || s.includes("pixtral") || s.includes("magistral")) return "mistral";
  if (s.includes("cohere") || s.includes("command-") || s.includes("aya")) return "cohere";
  if (s.includes("nemotron") || s.includes("nvidia")) return "nvidia";
  if (s.includes("grok") || s.includes("xai")) return "xai";
  return String(provider||"other").toLowerCase();
}
function _cathyPriors(provider, model, caps){
  const s = (String(provider||"") + " " + String(model||"")).toLowerCase();
  const cset = new Set(Array.isArray(caps) ? caps : []);
  let g = cset.has("vision") ? 76 : 25;
  let t = 72, a = 74, d = cset.has("tools") ? 78 : 55, v = 35, r = 80, b = 72;
  if (s.includes("live") || s.includes("realtime") || s.includes("audio") || s.includes("omni")) { v = 94; t = Math.max(t, 86); b = Math.max(b, 82); }
  if (s.includes("flash-lite") || s.includes("mini") || s.includes("haiku") || s.includes("nano") || s.includes("8b") || s.includes("small") || s.includes("luna")) {
    t = 93; b = 90; if (cset.has("vision")) g = 84; a = 74; d = Math.max(d, 82); r = 86;
  } else if (s.includes("flash") || s.includes("sonnet") || s.includes("4o") || s.includes("v4") || s.includes("pixtral") || s.includes("scout") || s.includes("maverick")) {
    if (cset.has("vision")) g = 89; t = 85; a = 84; d = Math.max(d, 87); b = 81; r = 85;
  }
  if (s.includes("astra") || s.includes("opus") || s.includes("pro") || s.includes("helium") || s.includes("hydrogen") || s.includes("r1") || s.includes("reasoning") || s.includes("thinking") || s.includes("o3") || s.includes("magistral")) {
    a = 95; d = Math.max(d, 92); if (cset.has("vision")) g = Math.max(g, 90); t = Math.min(t, 66); r = 83;
  }
  if (s.includes("groq") || s.includes("cerebras") || s.includes("sambanova") || s.includes("fireworks")) { t = Math.min(98, t + 12); b = Math.min(95, b + 8); }
  if (s.includes("google_gemini") || s.includes("gemini")) { v = Math.max(v, 82); if (cset.has("vision")) g = Math.max(g, 87); }
  if (s.includes("cohere") && s.includes("vision")) { g = Math.max(g, 83); d = Math.max(d, 80); }
  if (s.includes("free")) { r = Math.max(60, r - 8); }
  return [g, t, a, d, v, r, b];
}
function _cathyScoreStudioPool(modeObj){
  const reqCap = modeObj.cap || "chat";
  const pool = (CATHY_CATALOG_MODELS || []).filter(item => {
    const caps = Array.isArray(item.capabilities) ? item.capabilities : ["chat"];
    return reqCap === "chat" ? caps.includes("chat") : caps.includes(reqCap);
  });
  const scored = pool.map(item => {
    const caps = Array.isArray(item.capabilities) ? item.capabilities : ["chat"];
    const ax = _cathyPriors(item.provider, item.model, caps);
    let sum = 0;
    for (let i = 0; i < 7; i++) sum += modeObj.w[i] * ax[i];
    const score = Math.max(0, Math.min(100, sum / 100.0));
    return {
      provider: item.provider,
      model: item.model,
      caps: caps,
      family: _cathyFamily(item.provider, item.model),
      axes: ax,
      score: score,
      p95_ms: null,
      slot: "",
      status: caps.join(" · ")
    };
  }).sort((a, b) => b.score - a.score);

  const slotNames = ["Primary", "Fallback 1", "Fallback 2", "Rescue"];
  const usedProv = new Set();
  const usedFam = new Set();
  let si = 0;
  for (const row of scored) {
    if (si >= slotNames.length) break;
    if (!usedProv.has(row.provider) && !usedFam.has(row.family)) {
      row.slot = slotNames[si++];
      usedProv.add(row.provider);
      usedFam.add(row.family);
    }
  }
  for (const row of scored) {
    if (si >= slotNames.length) break;
    if (!row.slot && !usedProv.has(row.provider)) {
      row.slot = slotNames[si++];
      usedProv.add(row.provider);
    }
  }
  const assigned = scored.filter(r => r.slot);
  const rest = scored.filter(r => !r.slot);
  return assigned.concat(rest);
}
function renderCathyUI(liveData){
  const modeTabs = document.getElementById("cathyModeTabs");
  const matrixBody = document.getElementById("cathyMatrixBody");
  const ladderEl = document.getElementById("cathyLadder");
  const rankBody = document.getElementById("cathyRankBody");
  const pill = document.getElementById("cathyStatusPill");
  if (!modeTabs || !rankBody) return;

  const hasLive = Boolean(liveData && liveData.lane && Array.isArray(liveData.ranking));
  const curMode = CATHY_MODES.find(m => m.id === CATHY_SELECTED_MODE) || CATHY_MODES[0];

  modeTabs.innerHTML = CATHY_MODES.map(m =>
    '<button type="button" class="cathy-mbtn' + (m.id === CATHY_SELECTED_MODE ? ' active' : '') + '" data-cmode="' + m.id + '">' + _cathyEsc(m.label) + '</button>'
  ).join("");
  modeTabs.querySelectorAll("button[data-cmode]").forEach(btn => {
    btn.addEventListener("click", () => selectCathyMode(btn.getAttribute("data-cmode")));
  });

  if (matrixBody) {
    matrixBody.innerHTML = CATHY_MODES.map(m =>
      '<tr><td><strong>' + _cathyEsc(m.label) + '</strong></td><td>' + _cathyEsc(m.effort) + '</td><td style="font-family:monospace">' + m.w.join("/") + '</td><td>' + _cathyEsc(m.p) + '</td><td>' + _cathyEsc(m.f1) + '</td><td>' + _cathyEsc(m.f2) + '</td><td>' + _cathyEsc(m.r) + '</td></tr>'
    ).join("");
  }

  const activeEffort = hasLive ? String(liveData.thinking || curMode.effort).toUpperCase() : curMode.effort.split(" ")[0];
  if (ladderEl) {
    ladderEl.innerHTML = CATHY_LADDER.map(r =>
      '<div class="cathy-rung' + (activeEffort.includes(r.lvl) ? ' active' : '') + '"><b>' + r.lvl + '</b>' + _cathyEsc(r.desc) + '</div>'
    ).join("");
  }

  const studioRows = _cathyScoreStudioPool(curMode);
  const liveMap = new Map();
  if (hasLive) {
    for (const x of (liveData.ranking || [])) {
      liveMap.set(String(x.provider || "") + "::" + String(x.model || ""), x);
    }
  }
  const rows = studioRows.length ? studioRows.map(row => {
    const lv = liveMap.get(row.provider + "::" + row.model);
    if (!lv) return row;
    return Object.assign({}, row, {
      score: Number(lv.score || row.score),
      p95_ms: lv.p95_ms,
      status: lv.cooldown_s ? ("Cooldown " + lv.cooldown_s + "s") : (lv.samples ? ("Live · " + lv.samples + " samples") : row.status)
    });
  }) : (hasLive ? (liveData.ranking || []).map((x, idx) => ({
    slot: x.slot || (idx === 0 ? "Primary" : (idx <= 2 ? ("Fallback " + idx) : "Candidate")),
    score: Number(x.score || 0),
    provider: x.provider || "—",
    model: x.model || "—",
    axes: x.axes || null,
    p95_ms: x.p95_ms,
    status: x.cooldown_s ? ("Cooldown " + x.cooldown_s + "s") : (x.samples ? (x.samples + " samples") : "Live")
  })) : []);

  const provCount = new Set(rows.map(r => r.provider)).size;
  const totalCatalog = (CATHY_CATALOG_MODELS || []).length;

  if (pill) {
    pill.className = "cathy-pill " + (hasLive ? "live" : "preview");
    pill.textContent = hasLive
      ? ("● Live HyperDive (" + liveData.lane + " · " + provCount + " providers)")
      : ("● Studio Live Catalog (" + totalCatalog + " models · " + provCount + " providers)");
  }

  const laneEl = document.getElementById("cathyLaneVal");
  const primEl = document.getElementById("cathyPrimaryVal");
  const wEl = document.getElementById("cathyWeightsVal");
  const poolEl = document.getElementById("cathyPoolVal");
  const noteEl = document.getElementById("cathySourceNote");

  if (laneEl) laneEl.textContent = curMode.label + " · " + (hasLive ? (liveData.thinking || curMode.effort) : curMode.effort);
  if (primEl) {
    const pRow = rows[0];
    primEl.textContent = pRow ? (pRow.provider + " / " + pRow.model) : "No enabled models for this lane";
  }
  if (wEl) wEl.textContent = curMode.w.join(" / ");
  if (poolEl) poolEl.textContent = rows.length + " eligible (" + provCount + " providers · " + totalCatalog + " total)";
  if (noteEl) noteEl.textContent = "Showing top " + Math.min(rows.length, 30) + " of " + rows.length + " " + (curMode.cap || "chat") + "-capable models from your configured Studio providers";

  if (!rows.length) {
    rankBody.innerHTML = '<tr><td colspan="6" style="opacity:.75">No verified/enabled providers with discovered models for this lane yet. Open <b>1. Providers &amp; API Keys</b>, verify providers, and click <b>↻ Refresh</b>.</td></tr>';
  } else {
    rankBody.innerHTML = rows.slice(0, 30).map((row, idx) => {
      const cls = row.slot === "Primary" ? "p0" : (row.slot === "Fallback 1" ? "p1" : (row.slot === "Fallback 2" ? "p2" : ""));
      const pct = Math.max(0, Math.min(100, Number(row.score || 0)));
      const axTxt = Array.isArray(row.axes) ? row.axes.map(v => Math.round(v)).join("·") : (row.axes && typeof row.axes === "object" ? Object.values(row.axes).map(v => Math.round(Number(v)||0)).join("·") : "live");
      const p95 = (row.p95_ms !== null && row.p95_ms !== undefined) ? (Math.round(Number(row.p95_ms)) + " ms") : "—";
      return '<tr>' +
        '<td><span class="cathy-slot ' + cls + '">' + _cathyEsc(row.slot || ("#" + (idx + 1))) + '</span></td>' +
        '<td><span class="cathy-bar"><i style="width:' + pct.toFixed(1) + '%"></i></span><b>' + pct.toFixed(3) + '</b></td>' +
        '<td><b>' + _cathyEsc(row.provider) + '</b> / <code>' + _cathyEsc(row.model) + '</code></td>' +
        '<td style="font-family:monospace;font-size:11.5px;opacity:.82">' + _cathyEsc(axTxt) + '</td>' +
        '<td>' + _cathyEsc(p95) + '</td>' +
        '<td style="font-size:11.5px;opacity:.82">' + _cathyEsc(row.status || "Ready") + '</td>' +
        '</tr>';
    }).join("");
  }
}
function selectCathyMode(modeId){
  CATHY_SELECTED_MODE = modeId;
  renderCathyUI(CATHY_LAST_LIVE);
}
async function refreshCathy(){
  const box = document.getElementById("cathyBoard");
  try {
    const catRes = await fetch("/api/cathy/catalog", {cache:"no-store"});
    if (catRes.ok) {
      const cat = await catRes.json();
      if (cat && Array.isArray(cat.models)) CATHY_CATALOG_MODELS = cat.models;
    }
  } catch (_ce) {}
  try {
    const s = await (await fetch("/api/cathy", {cache:"no-store"})).json();
    if (!s || !s.lane) {
      CATHY_LAST_LIVE = null;
      if (box) box.textContent = "HyperDive live telemetry (127.0.0.1:8765) idle — displaying all " + CATHY_CATALOG_MODELS.length + " eligible models from your configured Studio providers above.";
      renderCathyUI(null);
      return;
    }
    CATHY_LAST_LIVE = s;
    if (box) {
      const rankLines = (s.ranking || []).map(x => (x.slot || "–") + "   " + Number(x.score || 0).toFixed(3) + " CAS    " + x.provider + " / " + x.model + "    p95 " + (x.p95_ms ?? "—") + " ms");
      const histLines = (s.history || []).slice(-6).map(x => (x.ok ? "✓ " : "↪ ") + x.provider + " / " + x.model + "  " + (x.ok ? "success" : (x.cooldown_s + " s cooldown")));
      box.textContent = [s.lane + " · " + s.thinking + " · " + s.provider + " / " + s.model + " · " + (s.failures || 0) + " recent failures", ...rankLines, ...histLines].join(String.fromCharCode(10));
    }
    renderCathyUI(s);
  } catch (_e) {
    CATHY_LAST_LIVE = null;
    if (box) box.textContent = "Open HyperDive to connect live telemetry on 127.0.0.1:8765.";
    renderCathyUI(null);
  }
}
refreshCathy();
setInterval(refreshCathy, 4000);

let STATE = null;
let ACTIVE_CAT = "All";
let SELECTED_PID = null;
let ACTIVE_MODE = "intelligence";

async function api(path, opts) {
  const res = await fetch(path, opts);
  return await res.json();
}

async function refreshPlansUI(){
  const grid = document.getElementById("planCardsGrid");
  if (!grid) return;
  try {
    const res = await fetch("/api/plans/status", {cache:"no-store"});
    if (!res.ok) return;
    const data = await res.json();
    const plans = Array.isArray(data.plans) ? data.plans : [];
    const esc = v => String(v ?? "").split("&").join("&amp;").split("<").join("&lt;").split(">").join("&gt;").split('"').join("&quot;");
    grid.innerHTML = plans.map(pl => {
      const badgeColor = pl.enabled && pl.ready
        ? "border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.14);color:#86efac"
        : (pl.ready
          ? "border-color:rgba(34,211,238,.45);background:rgba(34,211,238,.14);color:#67e8f9"
          : "border-color:rgba(251,191,36,.40);background:rgba(251,191,36,.12);color:#fde68a");
      const badgeText = pl.enabled && pl.ready
        ? "● Connected & Active"
        : (pl.ready ? "● Signed In — Click Enable" : (pl.cli_installed ? "○ Sign-In Needed" : "○ CLI Not Installed"));
      const primaryBtn = pl.enabled && pl.ready
        ? '<button type="button" class="btn" style="padding:5px 10px;font-size:12px" onclick="planAction(\'disconnect\',\'' + esc(pl.id) + '\')">Disable Plan</button>'
        : (pl.ready
          ? '<button type="button" class="btn primary" style="padding:5px 10px;font-size:12px" onclick="planAction(\'connect\',\'' + esc(pl.id) + '\')">Enable &amp; Sync Models</button>'
          : '<button type="button" class="btn primary" style="padding:5px 10px;font-size:12px" onclick="planAction(\'login\',\'' + esc(pl.id) + '\')">' + (pl.cli_installed ? 'Sign In (Browser OAuth)' : 'Install &amp; Sign In') + '</button>');
      const recheckBtn = !pl.ready
        ? '<button type="button" class="btn" style="padding:5px 10px;font-size:12px" onclick="planAction(\'connect\',\'' + esc(pl.id) + '\')">Verify &amp; Enable</button>'
        : '<button type="button" class="btn" style="padding:5px 10px;font-size:12px" onclick="planAction(\'login\',\'' + esc(pl.id) + '\')">Re-Sign In</button>';
      const modelsTxt = (pl.models && pl.models.length) ? ("Models: " + pl.models.join(", ")) : "";
      const cmdHint = !pl.ready ? ('<div style="margin-top:6px;font-size:11px;opacity:.75">Manual (' + esc(data.os_label || "Terminal") + '): <code style="user-select:all">' + esc(pl.setup_cmd) + '</code></div>') : "";
      return '<div style="padding:11px 13px;border-radius:10px;border:1px solid rgba(148,163,184,.22);background:rgba(128,128,128,.06)">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px">' +
          '<strong style="font-size:13.5px">' + esc(pl.name) + '</strong>' +
          '<span style="padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid;' + badgeColor + '">' + badgeText + '</span>' +
        '</div>' +
        '<div style="font-size:12px;opacity:.78;margin-bottom:6px">' + esc(pl.detail) + '</div>' +
        (modelsTxt ? '<div style="font-size:11.5px;opacity:.72;margin-bottom:8px">' + esc(modelsTxt) + '</div>' : '') +
        '<div style="display:flex;flex-wrap:wrap;gap:6px">' + primaryBtn + recheckBtn + '</div>' +
        cmdHint +
      '</div>';
    }).join("");
  } catch (_e) {}
}

async function planAction(action, pid){
  const msgEl = document.getElementById("planActionMsg");
  if (msgEl) msgEl.textContent = action === "login" ? "Opening sign-in window…" : "Updating plan…";
  try {
    const res = await fetch("/api/plans/" + action, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({id: pid})
    });
    const out = await res.json();
    if (msgEl) msgEl.textContent = out.message || (out.ok ? "Done." : "Failed.");
    await refreshPlansUI();
    if (typeof loadState === "function") await loadState();
    if (typeof refreshCathy === "function") await refreshCathy();
  } catch (e) {
    if (msgEl) msgEl.textContent = "Error: " + String(e);
  }
}
async function loadState() {
  STATE = await api("/api/state");
  renderHeader();
  if (typeof refreshPlansUI === 'function') refreshPlansUI();
  if (typeof renderCathyUI === 'function') renderCathyUI(CATHY_LAST_LIVE);
  renderCategories();
  renderProviderDropdown();
  renderProviders();
  renderModeTabs();
  renderModePanel();
  renderInstaller();
}

let KG_OPEN = false;
function toggleKaggleForm() { KG_OPEN = !KG_OPEN; renderKaggleBanner(); }
function loadKaggleFile(inp) {
  const f = inp.files && inp.files[0]; if (!f) return;
  const r = new FileReader();
  r.onload = () => { document.getElementById("kgToken").value = String(r.result || "").trim(); KG_OPEN = true; renderKaggleBanner(); saveKaggle(); };
  r.readAsText(f); inp.value = "";
}
function renderKaggleBanner() {
  const s = STATE.system || {}, ok = !!s.kaggle_configured;
  document.getElementById("kaggleBanner").style.borderColor = ok ? "#23664d" : "#f59e0b";
  const b = document.getElementById("kgBadge");
  b.textContent = ok ? "Kaggle Ready ✓" : "REQUIRED";
  b.style.color = ok ? "var(--ok)" : "#fde68a";
  document.getElementById("kgSummary").innerHTML = ok ? `Configured: <code>${s.kaggle_masked}</code> (${s.kaggle_source})` : 'Compulsory for McCarthy V15 — based on Cathy Architecture Kaggle Dual-T4 GPU &amp; critic pipelines (Windows &amp; Linux). Paste <code>KGAT_...</code> or upload <code>kaggle.json</code>.';
  document.getElementById("kgToggleBtn").style.display = ok ? "inline-block" : "none";
  document.getElementById("kgForm").style.display = (!ok || KG_OPEN) ? "block" : "none";
}
async function saveKaggle() {
  const m = document.getElementById("kgMsg"); m.className = "status-msg"; m.textContent = "Verifying Kaggle...";
  const res = await api("/api/kaggle/save", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({token: document.getElementById("kgToken").value, username: document.getElementById("kgUser").value})});
  m.className = "status-msg " + (res.ok ? "ok" : "err"); m.textContent = res.message;
  if (res.ok) { document.getElementById("kgToken").value = ""; KG_OPEN = false; await loadState(); }
}
async function deleteKaggle() {
  const res = await api("/api/kaggle/delete", {method: "POST"});
  document.getElementById("kgMsg").className = "status-msg ok"; document.getElementById("kgMsg").textContent = res.message;
  await loadState();
}
function renderHeader() {
  document.getElementById("savedCount").textContent = Object.keys(STATE.saved_providers || {}).length + " Configured";
  const s = STATE.system || {}, m = (s.active_mode && s.active_mode.label) ? s.active_mode.label : "Unknown";
  document.getElementById("sysPills").innerHTML =
    `<span class="pill ${s.kaggle_configured ? 'ok' : ''}">Kaggle: ${s.kaggle_configured ? 'Ready ✓' : 'REQUIRED'}</span>` +
    `<span class="pill ${s.bridge_active ? 'ok' : ''}">Bridge: ${s.bridge_active ? 'Active' : 'Stopped'}</span>` +
    `<span class="pill ${s.plugin_installed ? 'ok' : ''}">Claude UI: ${s.plugin_installed ? 'Installed' : 'Not Installed'}</span>` +
    `<span class="pill accent">Mode: ${m}</span>`;
  renderKaggleBanner();
}

function renderCategories() {
  const cats = ["All", ...new Set(STATE.providers.map(p => p.cat))];
  document.getElementById("catBar").innerHTML = cats.map(c =>
    `<button class="cat ${c === ACTIVE_CAT ? 'active' : ''}" onclick="setCat('${c}')">${c}</button>`
  ).join("");
}

function setCat(c) {
  ACTIVE_CAT = c;
  renderCategories();
  renderProviders();
}

function renderProviderDropdown() {
  const sel = document.getElementById("providerSelect");
  const cur = SELECTED_PID || "";
  sel.innerHTML = `<option value="">-- Select from ${STATE.providers.length} Providers --</option>` +
    STATE.providers.map(p => {
      const ok = STATE.saved_providers[p.id] ? " [SAVED]" : "";
      return `<option value="${p.id}" ${p.id === cur ? 'selected' : ''}>${p.name} (${p.cat})${ok}</option>`;
    }).join("");
}

function logoHtml(p) {
  let host = "";
  try { host = new URL(p.key_url).hostname.replace(/^(platform|console|app|dash|dashboard|cloud|studio|aistudio|developers|docs|build|suite|accounts|ai)\./, ""); } catch (_) {}
  const init = p.name.slice(0, 2).toUpperCase();
  const src = host ? `https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=64` : "";
  return `<span class="plogo">${src ? `<img src="${src}" alt="" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'">` : ""}<span class="pfb" style="display:${src ? 'none' : 'flex'}">${init}</span></span>`;
}

function renderProviders() {
  const q = document.getElementById("searchBox").value.trim().toLowerCase();
  const list = STATE.providers.filter(p =>
    (ACTIVE_CAT === "All" || p.cat === ACTIVE_CAT) &&
    (!q || p.name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q) || p.cat.toLowerCase().includes(q))
  );
  document.getElementById("providerGrid").innerHTML = list.map(p => {
    const sv = STATE.saved_providers[p.id];
    const cls = ["pcard", sv ? "saved" : "", SELECTED_PID === p.id ? "selected" : ""].join(" ");
    const tag = sv ? (sv.source === "env" ? "Env Locked ✓" : (sv.verified ? "Verified ✓" : "Saved")) : p.cat;
    return `<div class="${cls}" onclick="openProvider('${p.id}')">
      <div class="top">
        <div style="display:flex;align-items:center;gap:9px;min-width:0">${logoHtml(p)}<div class="name">${p.name}</div></div>
        <span class="badge ${sv ? 'ok' : ''}">${tag}</span>
      </div>
      <div class="sub">${sv ? (sv.masked || 'Enabled') : p.env}</div>
    </div>`;
  }).join("");
}

function openProvider(pid) {
  const p = STATE.providers.find(x => x.id === pid);
  if (!p) return;
  SELECTED_PID = pid;
  const sv = STATE.saved_providers[pid] || {};
  document.getElementById("kbLogo").innerHTML = logoHtml(p);
  document.getElementById("kbName").textContent = p.name;
  document.getElementById("kbCat").textContent = p.cat;
  document.getElementById("kbEnv").textContent = p.env;
  document.getElementById("kbLink").href = p.key_url;
  const keyInp = document.getElementById("kbKey");
  keyInp.value = "";
  keyInp.type = "password";
  keyInp.placeholder = sv.masked ? ("Saved: " + sv.masked + " (paste new key to replace)") : p.placeholder;
  document.getElementById("kbSavedHint").textContent = sv.masked
    ? ((sv.source === "env" ? "Env Locked (" + (sv.env_from || "process.env") + "): " : "Currently saved: ") + sv.masked + " | Active now (paste only to override).")
    : (p.style === "local" ? "Local runtime: key is optional; click Save to mark enabled." : "Paste your key above and click Save.");
  document.getElementById("kbBase").value = sv.base_url || p.base;
  document.getElementById("kbMsg").textContent = "";
  document.getElementById("keyBox").classList.add("open");
  document.getElementById("providerSelect").value = pid;
  renderProviders();
  document.getElementById("keyBox").scrollIntoView({behavior: "smooth", block: "nearest"});
}

function closeKeyBox() {
  SELECTED_PID = null;
  document.getElementById("keyBox").classList.remove("open");
  renderProviders();
}

function toggleMask() {
  const i = document.getElementById("kbKey");
  i.type = i.type === "password" ? "text" : "password";
}

async function saveProvider() {
  if (!SELECTED_PID) return;
  const msg = document.getElementById("kbMsg");
  msg.className = "status-msg";
  msg.textContent = "Saving...";
  const res = await api("/api/provider/save", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      id: SELECTED_PID,
      api_key: document.getElementById("kbKey").value,
      base_url: document.getElementById("kbBase").value,
    })
  });
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message || "Saved";
  await loadState();
  openProvider(SELECTED_PID);
  document.getElementById("kbMsg").className = "status-msg " + (res.ok ? "ok" : "err");
  document.getElementById("kbMsg").textContent = res.message || "Saved";
}

async function testProvider() {
  if (!SELECTED_PID) return;
  const msg = document.getElementById("kbMsg");
  msg.className = "status-msg";
  msg.textContent = "Testing connection...";
  const res = await api("/api/provider/test", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      id: SELECTED_PID,
      api_key: document.getElementById("kbKey").value,
      base_url: document.getElementById("kbBase").value,
    })
  });
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message;
}

function toggleCustomBox(force) {
  const b = document.getElementById("customBox");
  if (typeof force === "boolean") b.classList.toggle("open", force);
  else b.classList.toggle("open");
}

async function addCustomProvider() {
  const msg = document.getElementById("cpMsg");
  msg.className = "status-msg";
  msg.textContent = "Verifying & discovering models...";
  const res = await api("/api/custom-provider/add", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      name: document.getElementById("cpName").value,
      base_url: document.getElementById("cpBase").value,
      api_key: document.getElementById("cpKey").value,
      style: document.getElementById("cpStyle").value,
      manual_models: document.getElementById("cpModels").value,
    })
  });
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message || (res.ok ? "Added" : "Failed");
  if (res.ok) {
    document.getElementById("cpName").value = "";
    document.getElementById("cpBase").value = "";
    document.getElementById("cpKey").value = "";
    document.getElementById("cpModels").value = "";
    await loadState();
  }
}

async function deleteProvider() {
  if (!SELECTED_PID) return;
  const res = await api("/api/provider/delete", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({id: SELECTED_PID})
  });
  await loadState();
  openProvider(SELECTED_PID);
  document.getElementById("kbMsg").className = "status-msg ok";
  document.getElementById("kbMsg").textContent = res.message || "Removed";
}

function renderModeTabs() {
  const order = ["intelligence", "titan-max", "titan-gpu", "titan", "base"];
  document.getElementById("modeTabs").innerHTML = order.map(k => {
    const m = STATE.mode_meta[k];
    return `<button class="mtab ${k === ACTIVE_MODE ? 'active' : ''}" onclick="setModeTab('${k}')">${m.label} (${m.at})</button>`;
  }).join("");
}

function setModeTab(k) {
  ACTIVE_MODE = k;
  renderModeTabs();
  renderModePanel();
}

function renderModePanel() {
  const meta = STATE.mode_meta[ACTIVE_MODE];
  const owned = STATE.owned_models || [];
  const ownedMap = Object.fromEntries(owned.map(m => [m.id, m]));
  const sel = STATE.mode_models[ACTIVE_MODE] || {primary: "native/gemini-helium", active_10: [], standby: [], critics: []};
  const isRedTeam = (ACTIVE_MODE === "intelligence" || ACTIVE_MODE === "titan-max");
  const isPro = (ACTIVE_MODE === "titan-gpu");
  const slotLimit = isRedTeam ? 10 : (isPro ? 3 : 1);
  const activeList = (sel.active_10 || []).filter(id => ownedMap[id]);
  const standbyList = (sel.standby || []).filter(id => ownedMap[id]);

  const poolTitle = isRedTeam
    ? `Red-Team Pool (${activeList.length}/10 from your API keys)`
    : (isPro ? `Pro Ensemble (${activeList.length}/3 from your API keys — No 10-Model Red-Team)`
             : `Direct Single-Model Mode (No Red-Team)`);

  const poolHtml = owned.length === 0
    ? `<div style="margin:12px 0;padding:12px;border:1px solid #6b4e16;border-radius:10px;background:#241c0e;font-size:13px;color:#fde68a">
        <strong>No LLM API keys added yet.</strong> Using native <code>Gemini Helium</code>. Paste any LLM provider key in <strong>Tab 1</strong> and this mode will auto-select only models you actually have.
      </div>`
    : `<div style="margin:12px 0;padding:12px;border:1px solid #2e3340;border-radius:10px;background:#16181d">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">
          <strong style="font-size:13px;color:var(--ok)">${poolTitle}</strong>
          <span class="pill">Failover Backups (Your Keys): ${standbyList.length} ready</span>
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px">
          ${activeList.map((id, i) => `<span class="pill" style="display:inline-flex;align-items:center;gap:6px">#${i+1} <code>${id}</code> <button class="btn" style="padding:1px 6px;font-size:11px" title="Failover to next working model from your keys" onclick="testFailover('${id}')">Failover</button></span>`).join("")}
        </div>
        <div style="font-size:12px;color:var(--muted)">Auto-failover queue if any active model errors or hits a limit: ${standbyList.length ? standbyList.slice(0, 6).map((id, i) => `<code>#${slotLimit+1+i} ${id}</code>`).join(" ") : "All available models from your saved keys are already active."}</div>
      </div>`;

  // Sort YOUR API-key models FIRST, then show unconfigured catalog models below
  const catalog = STATE.mode_top10[ACTIVE_MODE] || [];
  const catMap = Object.fromEntries(catalog.map(m => [m.id, m]));
  const ownedRows = owned.map((m, idx) => {
    const c = catMap[m.id] || {};
    const isPrim = sel.primary === m.id;
    const isCrit = (sel.critics || []).includes(m.id);
    return `<tr>
      <td class="rank">#${idx + 1}</td>
      <td><strong>${c.name || m.name}</strong><div style="font-size:11px;color:var(--muted)"><code>${m.id}</code></div></td>
      <td>${c.role || ("Intelligence Score: " + (m.score || "Auto"))}</td>
      <td>${c.ctx || "Auto"}</td>
      <td><span class="badge ok">Your Key: ${m.providers.join(", ")}</span></td>
      <td><input type="radio" name="primaryModel" ${isPrim ? 'checked' : ''} onchange="pickPrimary('${m.id}')"></td>
      <td>${(isRedTeam || isPro) ? `<input type="checkbox" ${isCrit ? 'checked' : ''} onchange="toggleCritic('${m.id}', this.checked)">` : `<span style="color:var(--muted)">—</span>`}</td>
    </tr>`;
  });

  const unownedRows = catalog.filter(m => !ownedMap[m.id]).map(m => `<tr style="opacity:.48">
      <td>—</td>
      <td>${m.name}<div style="font-size:11px;color:var(--muted)"><code>${m.id}</code></div></td>
      <td>${m.role}</td>
      <td>${m.ctx}</td>
      <td><span class="badge">No API Key (${m.providers.slice(0,2).join(", ")})</span></td>
      <td>—</td>
      <td>—</td>
    </tr>`);

  const sepRow = unownedRows.length ? `<tr><td colspan="7" style="background:#15171c;color:var(--muted);font-size:12px;font-weight:600">Other Top Models (Not Selected — Add Provider Key in Tab 1 to Unlock)</td></tr>` : "";

  document.getElementById("modeCard").innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <div>
        <h2 style="margin:0;font-size:18px">${meta.label} — ${meta.tier}</h2>
        <div style="font-size:13px;color:var(--muted);margin-top:3px">${meta.desc}</div>
      </div>
      <div class="pill accent">Active Primary: ${sel.primary}</div>
    </div>
    ${poolHtml}
    <table>
      <thead><tr><th>Order</th><th>Model (Your API Keys Shown First)</th><th>Role</th><th>Context</th><th>Key Status</th><th>Primary</th><th>${(isRedTeam || isPro) ? 'Critic / Pool' : 'N/A'}</th></tr></thead>
      <tbody>${ownedRows.join("")}${sepRow}${unownedRows.join("")}</tbody>
    </table>`;
}
async function testFailover(id) {
  const res = await api("/api/pool/failover", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({mode:ACTIVE_MODE, failed_model:id, reason:"manual_or_429_test"})});
  const msg = document.getElementById("modeMsg");
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message;
  await loadState();
}

function pickPrimary(id) {
  STATE.mode_models[ACTIVE_MODE].primary = id;
  renderModePanel();
}

function toggleCritic(id, checked) {
  const arr = new Set(STATE.mode_models[ACTIVE_MODE].critics || []);
  if (checked) arr.add(id); else arr.delete(id);
  STATE.mode_models[ACTIVE_MODE].critics = Array.from(arr);
}

async function autoPickAll() {
  const msg = document.getElementById("modeMsg");
  msg.className = "status-msg";
  msg.textContent = "Auto-selecting highest-ranked available models for all 5 modes...";
  const res = await api("/api/modes/autopick", {method: "POST"});
  STATE.mode_models = res.mode_models;
  renderModePanel();
  msg.className = "status-msg ok";
  msg.textContent = res.message;
}

async function saveModes() {
  const msg = document.getElementById("modeMsg");
  msg.className = "status-msg";
  msg.textContent = "Saving & syncing to ~/.titan-verify/mode_models.json and GEMINI.md...";
  const res = await api("/api/modes/save", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(STATE.mode_models)
  });
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message;
  await loadState();
}

let UB_PFP_DATA = "";
let UB_PFP_URL = "";
const UB_THEMES = {
  "default": {bg:"linear-gradient(135deg,rgba(217,119,87,.18),rgba(26,25,29,.96))",bd:"rgba(217,119,87,.6)",pill:"linear-gradient(90deg,#d97757,#e89b6c)",pfg:"#161311",av:"linear-gradient(135deg,#d97757,#f59e0b)",sub:"#d6a997"},
  "black": {bg:"#0b0b0c",bd:"#2a2b2f",pill:"#242529",pfg:"#f3f4f6",av:"#1f2024",sub:"#9ca3af"},
  "pitch": {bg:"#000000",bd:"#1f1f22",pill:"#d97757",pfg:"#111111",av:"#141416",sub:"#a1a1aa"},
  "coral": {bg:"linear-gradient(135deg,rgba(217,119,87,.32),rgba(67,29,18,.92))",bd:"#f08a65",pill:"#ffedd5",pfg:"#431407",av:"linear-gradient(135deg,#fb923c,#d97757)",sub:"#fed7aa"},
  "neon": {bg:"linear-gradient(135deg,rgba(14,165,233,.18),rgba(15,23,42,.95))",bd:"#38bdf8",pill:"linear-gradient(90deg,#38bdf8,#34d399)",pfg:"#06131a",av:"linear-gradient(135deg,#0ea5e9,#10b981)",sub:"#7dd3fc"},
  "emerald": {bg:"linear-gradient(135deg,rgba(16,185,129,.2),rgba(12,26,22,.95))",bd:"#34d399",pill:"#a7f3d0",pfg:"#06281e",av:"linear-gradient(135deg,#10b981,#059669)",sub:"#6ee7b7"},
  "violet": {bg:"linear-gradient(135deg,rgba(139,92,246,.22),rgba(24,18,38,.95))",bd:"#a78bfa",pill:"#ede9fe",pfg:"#2e1065",av:"linear-gradient(135deg,#8b5cf6,#ec4899)",sub:"#ddd6fe"},
  "gold": {bg:"linear-gradient(135deg,rgba(245,158,11,.22),rgba(28,22,10,.95))",bd:"#fbbf24",pill:"linear-gradient(90deg,#fbbf24,#f59e0b)",pfg:"#1c1203",av:"linear-gradient(135deg,#f59e0b,#eab308)",sub:"#fde68a"}
};

function handlePfpSelect(inp) {
  const f = inp.files && inp.files[0];
  if (!f) return;
  document.getElementById("ubPfpName").textContent = f.name;
  const reader = new FileReader();
  reader.onload = () => { UB_PFP_DATA = String(reader.result || ""); UB_PFP_URL = UB_PFP_DATA; renderUltraPreview(); };
  reader.readAsDataURL(f); inp.value = "";
}

function renderUltraPreview() {
  const name = (document.getElementById("ubName")?.value || "").trim() || "Your Name";
  const badge = (document.getElementById("ubBadge")?.value || "").trim() || "Ultra subscriber";
  const th = UB_THEMES[document.getElementById("ubTheme")?.value || "default"] || UB_THEMES.default;
  const init = name.split(/\s+/).map(w => w[0] || "").join("").slice(0, 2).toUpperCase() || "U";
  const avHtml = UB_PFP_URL
    ? `<img src="${UB_PFP_URL}" alt="" style="width:28px;height:28px;border-radius:8px;object-fit:cover;flex-shrink:0">`
    : `<div style="width:28px;height:28px;border-radius:8px;background:${th.av};color:#111;font-weight:800;font-size:12px;display:flex;align-items:center;justify-content:center;flex-shrink:0">${init}</div>`;
  const el = document.getElementById("ubPreview");
  if (!el) return;
  el.innerHTML = `<div style="padding:10px 11px;border-radius:11px;background:${th.bg};border:1px solid ${th.bd};display:flex;align-items:center;gap:9px">
    ${avHtml}
    <div><div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap"><strong style="font-size:13px">${name}</strong><span style="font-size:10px;font-weight:700;padding:2px 7px;border-radius:999px;background:${th.pill};color:${th.pfg}">${badge}</span></div><div style="font-size:10.5px;color:${th.sub};margin-top:2px">Claude Code Ultra</div></div>
  </div>`;
}

async function saveUltraBanner() {
  const msg = document.getElementById("instMsg");
  msg.className = "status-msg"; msg.textContent = "Saving banner & theme...";
  const res = await api("/api/ultra-banner/save", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({name: document.getElementById("ubName").value, badge: document.getElementById("ubBadge").value, theme: document.getElementById("ubTheme")?.value || "default", pfp_data_url: UB_PFP_DATA})
  });
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message; UB_PFP_DATA = ""; await loadState();
}

async function removeUltraBanner() {
  const msg = document.getElementById("instMsg");
  const res = await api("/api/ultra-banner/delete", {method: "POST"});
  msg.className = "status-msg ok"; msg.textContent = res.message;
  UB_PFP_DATA = ""; UB_PFP_URL = "";
  if (document.getElementById("ubPfpName")) document.getElementById("ubPfpName").textContent = "No custom PFP selected (initials fallback)";
  await loadState();
}

function renderInstaller() {
  const s = STATE.system || {};
  document.getElementById("stPlugin").innerHTML = s.plugin_installed
    ? '<span class="badge ok">Installed in ~/.config/BetterGravity/plugins</span>'
    : '<span class="badge">Not installed yet</span>';
  document.getElementById("stBridge").innerHTML = s.bridge_active
    ? '<span class="badge ok">Running (systemd --user active)</span>'
    : '<span class="badge">Stopped</span>';
  const ub = STATE.ultra_banner || {};
  if (document.getElementById("ubName") && !document.getElementById("ubName").value && ub.name) document.getElementById("ubName").value = ub.name;
  if (document.getElementById("ubBadge") && ub.badge) document.getElementById("ubBadge").value = ub.badge;
  if (document.getElementById("ubTheme") && ub.theme) document.getElementById("ubTheme").value = ub.theme;
  if (!UB_PFP_DATA && ub.pfp_url) { UB_PFP_URL = ub.pfp_url; if (document.getElementById("ubPfpName")) document.getElementById("ubPfpName").textContent = "Custom PFP active"; }
  renderUltraPreview();
  const em = STATE.exec_mode || {label: "Balanced", exec_mode: "acceptEdits", desc: ""};
  if (document.getElementById("stExecMode")) document.getElementById("stExecMode").innerHTML = `<span class="badge ok">Active: ${em.label} (${em.exec_mode})</span><div style="font-size:12px;color:var(--muted);margin-top:4px">${em.desc || ""}</div>`;
  document.getElementById("stMcp").innerHTML =
    'MCP Servers: ' + ((s.mcp_servers && s.mcp_servers.length) ? s.mcp_servers.map(x => `<code>${x}</code>`).join(" ") : 'none');
}

async function runAction(action) {
  const msg = document.getElementById("instMsg");
  msg.className = "status-msg";
  msg.textContent = "Running " + action + "...";
  const res = await api("/api/action", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action})
  });
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message;
  await loadState();
}

async function setExecMode(exec_mode) {
  const msg = document.getElementById("instMsg");
  const res = await api("/api/exec-mode", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({exec_mode})});
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message;
  await loadState();
}

async function switchMode(mode) {
  const msg = document.getElementById("instMsg");
  const res = await api("/api/action", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "switch_mode", mode})
  });
  msg.className = "status-msg " + (res.ok ? "ok" : "err");
  msg.textContent = res.message;
  await loadState();
}

document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".section").forEach(s => s.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("sec-" + btn.dataset.tab).classList.add("active");
  });
});
document.getElementById("searchBox").addEventListener("input", renderProviders);
document.getElementById("providerSelect").addEventListener("change", e => { if (e.target.value) openProvider(e.target.value); });

loadState();
</script>
</body>
</html>
'''


class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def server_activate(self) -> None:
        self.cathy_token = cathy.bridge_token(TITAN_DIR)
        super().server_activate()



class StudioHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict):
        self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    def _read_body(self) -> dict:
        length = min(int(self.headers.get("Content-Length", "0") or 0), 65536)
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        try:
            d = json.loads(raw)
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def _local_browser(self) -> bool:
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return host in allowed and (origin is None or origin == "http://" + host)

    def do_GET(self) -> None:
        if not self._local_browser():
            return self._json(403, {"error": "Use the local Setup Studio URL"})
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._send(200, HTML_PAGE.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/api/cathy/providers":
            return cathy.serve(self,sys.modules[__name__],False)
        if path == "/api/cathy/catalog":
            try:
                try:
                    import mccarthy_gateway as _mgw
                except ImportError:
                    from antigravity_ui import mccarthy_gateway as _mgw
                _cat = get_all_providers()
                _st = read_providers_store()
                _hp = TITAN_DIR / "redteam_health.json"
                _hl = json.loads(_hp.read_text()) if _hp.is_file() else {}
                _rows = _mgw.inventory(_cat, _st, MEDIA_ONLY_PROVIDERS, _hl, _mgw.probe_local)
                return self._json(200, {"models": _rows, "catalog_size": len(_cat)})
            except Exception:
                return self._json(200, {"models": [], "catalog_size": 0})
        if path == "/api/plans/status":
            return self._json(200, get_plans_status())
        if path == "/api/cathy":
            return self._json(200,cathy.telemetry())
        if path == "/api/state":
            raw_store = read_providers_store()
            safe_saved = {}
            for pid, v in raw_store.items():
                if not isinstance(v, dict):
                    continue
                safe_saved[pid] = {
                    "masked": mask_key(v.get("api_key", "")),
                    "base_url": v.get("base_url", ""),
                    "enabled": bool(v.get("enabled", True)),
                    "verified": bool(v.get("verified", False)), "verify_msg": v.get("verify_msg", ""), "source": v.get("source", "gui"), "env_from": v.get("env_from", ""), "updated_at": v.get("updated_at", ""),
                }
            return self._json(200, {
                "providers": get_all_providers(),
                "saved_providers": safe_saved,
                "mode_meta": MODE_META,
                "mode_top10": MODE_TOP10,
                "mode_models": read_mode_models(),
                "owned_models": build_owned_models(raw_store),
                "system": system_status(),
                "exec_mode": read_exec_mode_state(),
                "ultra_banner": read_ultra_banner(),
            })
        return self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._local_browser():
            return self._json(403, {"error": "Use the local Setup Studio URL"})
        path = urlparse(self.path).path
        if path == "/api/cathy/complete":
            return cathy.serve(self,sys.modules[__name__],True)
        body = self._read_body()

        if path == "/api/kaggle/save":
            cred = parse_kaggle_input(str(body.get("token", "")), str(body.get("username", "")))
            chk = verify_kaggle_credentials(cred)
            if not chk["ok"]:
                return self._json(400, {"ok": False, "message": chk["message"]})
            save_kaggle_credentials(cred)
            return self._json(200, {"ok": True, "message": f"Verified & saved Kaggle credentials ({chk['message']})."})

        if path == "/api/kaggle/delete":
            KAGGLE_TOKEN_FILE.unlink(missing_ok=True)
            KAGGLE_JSON_FILE.unlink(missing_ok=True)
            for k in ("KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_KEY"):
                os.environ.pop(k, None)
            write_providers_store(read_providers_store(include_env=False))
            return self._json(200, {"ok": True, "message": "Removed Kaggle credentials."})

        if path == "/api/custom-provider/add":
            name = str(body.get("name", "")).strip()
            base_url = str(body.get("base_url", "")).strip().rstrip("/")
            api_key = str(body.get("api_key", "")).strip()
            style = str(body.get("style", "openai")).strip()
            manual = [x.strip() for x in str(body.get("manual_models", "")).split(",") if x.strip()]
            if not name or not base_url.startswith(("http://", "https://")):
                return self._json(400, {"ok": False, "message": "Enter a Provider Name and a valid http(s):// Base URL."})
            if not api_key and style != "local":
                return self._json(400, {"ok": False, "message": "Paste an API key (or pick Local / No-Key style)."})
            slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "provider"
            pid = f"custom_{slug}"
            custom_list = [c for c in load_custom_providers() if c.get("id") != pid]
            new_meta = {
                "id": pid, "name": name, "cat": "Custom", "env": f"CUSTOM_{slug.upper()}_API_KEY",
                "base": base_url, "style": style if style in ("openai", "anthropic", "local") else "openai",
                "key_url": base_url, "placeholder": "custom key", "manual_models": manual, "is_custom": True,
            }
            custom_list.append(new_meta)
            save_custom_providers(custom_list)
            get_all_providers()
            check = test_provider_connection(pid, api_key, base_url)
            if not check["ok"] and style != "local" and not manual:
                save_custom_providers([c for c in custom_list if c.get("id") != pid])
                get_all_providers()
                return self._json(400, {"ok": False, "message": f"Custom provider check failed: {check['message']}"})
            models = discover_provider_models(pid, api_key, base_url)
            store = read_providers_store(include_env=False)
            store[pid] = {
                "api_key": api_key, "base_url": base_url, "env": new_meta["env"], "enabled": True,
                "verified": bool(check["ok"]), "verify_msg": check["message"], "models": models,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            write_providers_store(store)
            write_mode_models(auto_pick_models(read_providers_store(include_env=True)))
            return self._json(200, {"ok": True, "message": f"Added custom provider '{name}' ({len(models)} model(s) discovered) & re-ranked Best-10 pool."})

        if path == "/api/plans/login":
            return self._json(200, launch_plan_login(str(body.get("id", "")).strip()))
        if path == "/api/plans/connect":
            return self._json(200, connect_subscription_plan(str(body.get("id", "")).strip()))
        if path == "/api/plans/disconnect":
            return self._json(200, disconnect_subscription_plan(str(body.get("id", "")).strip()))
        if path == "/api/provider/save":
            pid = str(body.get("id", "")).strip()
            meta = PROVIDER_MAP.get(pid)
            if not meta:
                return self._json(400, {"ok": False, "message": "Unknown provider"})
            store = read_providers_store(include_env=False)
            prev = store.get(pid) or {}
            new_key = str(body.get("api_key", "")).strip() or str(prev.get("api_key", "")).strip()
            base_url = str(body.get("base_url", "")).strip() or meta["base"]
            if not new_key and meta["style"] not in ("local", "cli_oauth"):
                return self._json(400, {"ok": False, "message": "Please paste an API key before saving."})
            check = test_provider_connection(pid, new_key, base_url)
            if not check["ok"] and meta["style"] != "local":
                return self._json(400, {"ok": False, "message": f"Key verification failed — not saved: {check['message']}"})
            store[pid] = {
                "api_key": new_key,
                "base_url": base_url,
                "env": meta["env"],
                "enabled": True,
                "verified": bool(check["ok"]),
                "verify_msg": check["message"],
                "models": discover_provider_models(pid, new_key, base_url),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            write_providers_store(store)
            write_mode_models(auto_pick_models(read_providers_store(include_env=True)))
            extra = " + synced Hugging Face MCP" if pid == "huggingface" else ""
            return self._json(200, {"ok": True, "message": f"Verified & saved {meta['name']} ({check['message']}){extra}. Updated Best-10 + #11+ pool."})

        if path == "/api/provider/delete":
            pid = str(body.get("id", "")).strip()
            store = read_providers_store(include_env=False)
            store.pop(pid, None)
            write_providers_store(store)
            if pid.startswith("custom_"):
                save_custom_providers([c for c in load_custom_providers() if c.get("id") != pid])
                get_all_providers()
            write_mode_models(auto_pick_models(read_providers_store(include_env=True)))
            return self._json(200, {"ok": True, "message": f"Removed {pid} & refreshed Best-10 pool."})

        if path == "/api/pool/failover":
            mode = str(body.get("mode", "intelligence"))
            failed_id = str(body.get("failed_model", ""))
            reason = str(body.get("reason", "error_or_limit"))
            return self._json(200, swap_failed_model(mode, failed_id, reason))

        if path == "/api/provider/test":
            pid = str(body.get("id", "")).strip()
            store = read_providers_store()
            key = str(body.get("api_key", "")).strip() or str((store.get(pid) or {}).get("api_key", "")).strip()
            base_url = str(body.get("base_url", "")).strip() or str((store.get(pid) or {}).get("base_url", "")).strip()
            return self._json(200, test_provider_connection(pid, key, base_url))

        if path == "/api/modes/autopick":
            store = read_providers_store(include_env=True)
            cache = read_discovered_cache()
            changed = False
            ensure_discovered_models(store, force=True)
            for pid, entry in ():
                    found = discover_provider_models(pid, entry["api_key"], entry.get("base_url", ""))
                    if found:
                        entry["models"] = found
                        cache[pid] = found
                        changed = True
            if changed:
                write_discovered_cache(cache)
            picked = auto_pick_models(store)
            write_mode_models(picked)
            n_owned = len(build_owned_models(store))
            return self._json(200, {
                "ok": True,
                "mode_models": picked,
                "message": f"Auto-picked strictly from your {n_owned} available API-key model(s) (including Env Locked keys) and synced GEMINI.md." if n_owned else "No LLM API keys detected yet — set all modes to native Gemini Helium.",
            })

        if path == "/api/modes/save":
            store = read_providers_store(include_env=True)
            owned = build_owned_models(store)
            owned_ids = [m["id"] for m in owned]
            routes = {m["id"]: m["provider"] for m in owned}
            cur = read_mode_models()
            for mode in MODE_TOP10:
                if mode not in body or not isinstance(body[mode], dict):
                    continue
                lim = MODE_SLOT_LIMIT.get(mode, 1)
                if not owned_ids:
                    cur[mode] = {"primary": "native/gemini-helium", "critics": [], "active_10": [], "standby": [], "routes": {}, "live_available": 0, "slot_limit": lim, "updated_at": datetime.now(timezone.utc).isoformat()}
                    continue
                prim = str(body[mode].get("primary", ""))
                if prim not in owned_ids:
                    prim = owned_ids[0]
                picked = [prim]
                for c in (body[mode].get("critics") or []):
                    cs = str(c)
                    if cs in owned_ids and cs not in picked:
                        picked.append(cs)
                # Fill remaining slots up to mode limit from top-ranked owned models
                for mid in owned_ids:
                    if len(picked) >= lim:
                        break
                    if mid not in picked:
                        picked.append(mid)
                active = picked[:lim]
                standby = [m for m in owned_ids if m not in active]
                cur[mode] = {
                    "primary": active[0],
                    "critics": active[1:],
                    "active_10": active,
                    "standby": standby,
                    "routes": {mid: routes[mid] for mid in (active + standby[:25]) if mid in routes},
                    "failed": (cur.get(mode) or {}).get("failed") or [],
                    "live_available": len(owned_ids),
                    "slot_limit": lim,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            write_mode_models(cur)
            return self._json(200, {"ok": True, "message": "Saved & synced active Red-Team pool and failover queue to GEMINI.md."})

        if path == "/api/ultra-banner/save":
            return self._json(200, install_ultra_banner_plugin(str(body.get("name", "")), str(body.get("badge", "Ultra subscriber")), str(body.get("pfp_data_url", "")), str(body.get("theme", "default"))))

        if path == "/api/ultra-banner/delete":
            return self._json(200, remove_ultra_banner_plugin())

        if path == "/api/exec-mode":
            return self._json(200, set_exec_mode_state(str(body.get("exec_mode", "acceptEdits"))))

        if path == "/api/action":
            act = str(body.get("action", ""))
            if act == "install_plugin":
                return self._json(200, {"ok": True, "message": install_claude_plugin_local()})
            if act == "restart_bridge":
                ok, msg = restart_bridge_cross_platform()
                return self._json(200, {"ok": ok, "message": msg})
            if act == "switch_mode":
                mode = str(body.get("mode", "titan-max"))
                try:
                    urllib.request.urlopen(urllib.request.Request(BRIDGE_URL, data=json.dumps({"mode": mode}).encode(), headers={"Content-Type": "application/json"}, method="POST"), timeout=3).read()
                    return self._json(200, {"ok": True, "message": f"Switched active mode to {mode}."})
                except Exception as exc:
                    return self._json(500, {"ok": False, "message": f"Bridge unreachable: {exc}"})
            return self._json(400, {"ok": False, "message": "Unknown action"})

        return self._json(404, {"error": "not found"})

    def log_message(self, *args):
        return







# ORION_CC_EXEC_NORM_START
_CC_EXEC_ALIAS = {
    'default': 'default', 'manual': 'default', 'request_review': 'default', 'request review': 'default',
    'acceptedits': 'acceptEdits', 'accept_edits': 'acceptEdits', 'accept edits': 'acceptEdits', 'balanced': 'acceptEdits',
    'auto': 'auto', 'autonomous': 'auto',
    'bypasspermissions': 'bypassPermissions', 'bypass_permissions': 'bypassPermissions', 'bypass permissions': 'bypassPermissions', 'turbo': 'bypassPermissions',
}
def _norm_cc_exec_mode(val):
    k = str(val or 'acceptEdits').strip()
    return _CC_EXEC_ALIAS.get(k.lower(), 'acceptEdits')
# ORION_CC_EXEC_NORM_END

if __name__ == "__main__":
    print(f"[orion-gui] Listening on http://{HOST}:{PORT}", flush=True)
    ReusableServer((HOST, PORT), StudioHandler).serve_forever()
