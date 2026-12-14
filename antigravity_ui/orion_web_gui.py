#!/usr/bin/env python3
"""Orion V9 Web Setup Studio: 70+ providers, key manager, Top-10 model picker per mode, and 1-click installer."""
import json
import os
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

ROUTER_PROVIDERS = {"openrouter", "vercel_ai", "portkey", "litellm", "requesty", "helicone", "unify", "martian", "edenai", "aimlapi"}

MODE_META = {
    "intelligence": {"label": "Fable 5.2", "at": "@intelligence", "tier": "BEST (Flagship Intelligence + Media Studio)", "desc": "Highest-accuracy frontier reasoning, 5-provider fusion, Red-Team & Arbiter."},
    "titan-max": {"label": "Opus 5.5", "at": "@titan-max", "tier": "INSANE (Heavy Coding + Critic Cascade)", "desc": "Deep local TDD, terminal coding, adversarial edge-case audits & keyframe critique."},
    "titan-gpu": {"label": "Sonnet 5.5", "at": "@titan-gpu", "tier": "HIGH-SPEED PRO (Balanced Ensemble)", "desc": "Fast multi-provider coding & critic ensemble with balanced cost and speed."},
    "titan": {"label": "Haiku 5.5", "at": "@titan", "tier": "FAST VERIFIED (Low-Latency Checks)", "desc": "Sub-second verification, rapid local TDD, linting, and budget-friendly drafting."},
    "base": {"label": "Hydrogen 4", "at": "Standard", "tier": "STANDARD (Direct / Free / Local-First)", "desc": "Direct everyday chat, free-tier APIs, and local Ollama/LM Studio models."},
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


def ensure_dirs():
    TITAN_DIR.mkdir(parents=True, exist_ok=True)


def secure_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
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
    lines = ["# Managed by Orion V9 Web Setup Studio (do not commit)"]
    for pid, entry in sorted(store.items()):
        meta = PROVIDER_MAP.get(pid)
        key = str((entry or {}).get("api_key", "")).strip()
        if meta and key:
            safe_val = key.replace('"', '\\"')
            lines.append(f'{meta["env"]}="{safe_val}"')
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
    if MODE_MODELS_FILE.is_file():
        try:
            d = json.loads(MODE_MODELS_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict) and any(k in d for k in MODE_TOP10):
                return d
        except (OSError, ValueError):
            pass
    return auto_pick_models(read_providers_store())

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


def test_provider_connection(pid: str, key: str, base_url: str) -> dict:
    meta = PROVIDER_MAP.get(pid)
    if not meta:
        return {"ok": False, "message": "Unknown provider"}
    key = (key or "").strip()
    url = (base_url or meta["base"]).rstrip("/")
    style = meta["style"]
    if not key and style != "local":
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
    bridge_active = False
    active_mode = {}
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", "titan-mode-bridge.service"], capture_output=True, text=True, timeout=3)
        bridge_active = r.stdout.strip() == "active"
    except Exception:
        pass
    try:
        with urllib.request.urlopen(BRIDGE_URL, timeout=1.5) as resp:
            active_mode = json.loads(resp.read().decode("utf-8"))
    except Exception:
        pass
    plugin_installed = (HOME / ".config/BetterGravity/plugins/titan-mode-switcher").is_dir()
    mcp_servers = []
    if MCP_CONFIG_FILE.is_file():
        try:
            mcp_servers = list(json.loads(MCP_CONFIG_FILE.read_text(encoding="utf-8")).get("mcpServers", {}).keys())
        except Exception:
            pass
    return {
        "bridge_active": bridge_active,
        "active_mode": active_mode,
        "plugin_installed": plugin_installed,
        "mcp_servers": mcp_servers,
        "repo_dir": str(REPO_DIR),
    }


MEDIA_ONLY_PROVIDERS = {"huggingface", "fal", "pollinations", "runway", "kling", "elevenlabs"}
MODE_SLOT_LIMIT = {"intelligence": 10, "titan-max": 10, "titan-gpu": 3, "titan": 1, "base": 1}
BAD_MODEL_TOKENS = ("embed", "whisper", "tts", "dall-e", "moderation", "transcribe", "rerank", "sora", "veo", "imagen", "audio", "speech", "realtime", "aqa", "bison", "decider", "guard", "ocr")
FREE_QUALITY_HINTS = ("muse", "nemotron", "deepseek", "qwen", "gemma", "llama", "mistral", "kimi", "glm", "minimax", "gpt-oss", "coder", "devstral", "hermes", "r1", "thinking", "ultra", "super")
_OR_TIER_CACHE = {}


def openrouter_has_paid_credits(key: str) -> bool:
    key = (key or "").strip()
    if not key:
        return False
    if key in _OR_TIER_CACHE:
        return _OR_TIER_CACHE[key]
    hdrs = {"Authorization": f"Bearer {key}", "User-Agent": "Orion-V9-Studio/1.0"}
    paid = False
    try:
        r1 = urllib.request.urlopen(urllib.request.Request("https://openrouter.ai/api/v1/auth/key", headers=hdrs), timeout=6)
        d1 = json.loads(r1.read().decode("utf-8", errors="ignore")).get("data") or {}
        if d1.get("is_free_tier") is False:
            paid = True
            rem = d1.get("limit_remaining")
            if rem is not None and float(rem) <= 0.005:
                paid = False
    except Exception:
        pass
    if paid:
        try:
            r2 = urllib.request.urlopen(urllib.request.Request("https://openrouter.ai/api/v1/credits", headers=hdrs), timeout=6)
            d2 = json.loads(r2.read().decode("utf-8", errors="ignore")).get("data") or {}
            bal = float(d2.get("total_credits", 0) or 0) - float(d2.get("total_usage", 0) or 0)
            if bal <= 0.005:
                paid = False
        except Exception:
            pass
    _OR_TIER_CACHE[key] = paid
    return paid


def discover_provider_models(pid: str, key: str, base_url: str) -> list:
    meta = PROVIDER_MAP.get(pid)
    if not meta or pid in MEDIA_ONLY_PROVIDERS:
        return []
    url = (base_url or meta["base"]).rstrip("/")
    style = meta["style"]
    hdrs = {"User-Agent": "Orion-V9-Studio/1.0"}
    try:
        if pid == "openrouter":
            paid = openrouter_has_paid_credits(key)
            req = urllib.request.Request("https://openrouter.ai/api/v1/models", headers={**hdrs, "Authorization": f"Bearer {key}"})
            items = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8", errors="ignore")).get("data", [])
            scored = []
            for m in items:
                if not isinstance(m, dict) or not m.get("id"):
                    continue
                mid = str(m["id"])
                low = mid.lower()
                if mid == "openrouter/free" or any(t in low for t in BAD_MODEL_TOKENS):
                    continue
                pr = m.get("pricing") or {}
                try:
                    p_in = float(pr.get("prompt", "1") or 1)
                    p_out = float(pr.get("completion", "1") or 1)
                    p_req = float(pr.get("request", "0") or 0)
                except (ValueError, TypeError):
                    continue
                is_free = (p_in == 0.0 and p_out == 0.0 and p_req == 0.0)
                if not paid and not is_free:
                    continue
                ctx = int(m.get("context_length") or 0)
                hint = sum(1 for h in FREE_QUALITY_HINTS if h in low)
                scored.append((1 if is_free else 0, hint, ctx, mid))
            scored.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3]))
            return [x[3] for x in scored[:45]]
        if pid == "google_gemini":
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}", headers=hdrs)
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
            raw = ["google/" + m["name"].replace("models/", "") for m in data.get("models", []) if "generateContent" in (m.get("supportedGenerationMethods") or [])]
        elif style == "anthropic":
            req = urllib.request.Request(f"{url}/models", headers={**hdrs, "x-api-key": key, "anthropic-version": "2023-06-01"})
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
            raw = ["anthropic/" + m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
        elif style in ("openai", "local"):
            h = {**hdrs, "Authorization": f"Bearer {key}"} if key else hdrs
            req = urllib.request.Request(f"{url}/models", headers=h)
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore"))
            raw = [m["id"] if ("/" in m["id"] or pid in ROUTER_PROVIDERS) else f"{pid}/{m['id']}" for m in (data.get("data", []) if isinstance(data, dict) else []) if isinstance(m, dict) and m.get("id")]
        else:
            raw = []
    except Exception:
        raw = []
    clean = []
    for mid in raw:
        if not any(t in mid.lower() for t in BAD_MODEL_TOKENS) and mid not in clean:
            clean.append(mid)
    return clean[:40]


def build_owned_models(store: dict) -> list:
    llm_saved = {
        pid: v for pid, v in store.items()
        if pid not in MEDIA_ONLY_PROVIDERS and isinstance(v, dict) and ((v.get("api_key") and v.get("verified", True)) or (PROVIDER_MAP.get(pid, {}).get("style") == "local" and v.get("enabled")))
    }
    if not llm_saved:
        return []
    saved_ids = set(llm_saved.keys())
    or_paid = openrouter_has_paid_credits(llm_saved["openrouter"].get("api_key", "")) if "openrouter" in llm_saved else False
    paid_routers = {r for r in (saved_ids & ROUTER_PROVIDERS) if r != "openrouter" or or_paid}
    owned, seen = [], set()
    # 1. Ranked models ONLY if backed by a direct provider key OR a paid router with credits
    for idx, m in enumerate(RANKED_POOL, 1):
        direct = [p for p in m["providers"] if p in saved_ids and p != "openrouter"]
        via = direct or (sorted(paid_routers) if (paid_routers and "openrouter" in m["providers"]) else [])
        if via and m["id"] not in seen:
            seen.add(m["id"])
            owned.append({"id": m["id"], "name": m["name"], "provider": via[0], "providers": via, "rank": idx, "live": True})
    # 2. Live discovered accessible models (e.g., OpenRouter $0 :free models, Gemini/Groq/Ollama models)
    for pid, entry in llm_saved.items():
        tag = "openrouter (FREE $0)" if (pid == "openrouter" and not or_paid) else pid
        for mid in (entry.get("models") or []):
            if mid not in seen:
                seen.add(mid)
                owned.append({"id": mid, "name": mid.split("/")[-1], "provider": pid, "providers": [tag], "rank": 50, "live": True})
    return owned

def auto_pick_models(store: dict) -> dict:
    owned = build_owned_models(store)
    owned_ids = [m["id"] for m in owned]
    selected = {}
    for mode, top10 in MODE_TOP10.items():
        limit = MODE_SLOT_LIMIT.get(mode, 1)
        # Prefer mode-appropriate ordering strictly within owned_ids
        mode_pref = [m["id"] for m in top10 if m["id"] in owned_ids]
        ordered = []
        for mid in (mode_pref + owned_ids):
            if mid not in ordered:
                ordered.append(mid)
        if ordered:
            active = ordered[:limit]
            standby = ordered[limit:]
            primary = active[0]
            critics = active[1:]
        else:
            active, standby, primary, critics = [], [], "native/gemini-4-hydrogen", []
        selected[mode] = {
            "primary": primary,
            "critics": critics,
            "active_10": active,
            "standby": standby,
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
    active = list(entry.get("active_10") or ([] if entry.get("primary") == "native/gemini-4-hydrogen" else [entry.get("primary", "")]))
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
<title>Orion V9 — Provider & Model Studio</title>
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
      <h1>Orion V9 Setup Studio <span class="pill accent">70 Providers</span> <span id="savedCount" class="pill ok">0 Configured</span></h1>
      <div style="font-size:13px;color:var(--muted);margin-top:4px">Pick providers, paste keys locally (chmod 600), and assign Top-10 models to each Antigravity mode.</div>
    </div>
    <div id="sysPills" style="display:flex;gap:8px;flex-wrap:wrap"></div>
  </header>

  <div class="tabs">
    <button class="tab active" data-tab="providers">1. Providers &amp; API Keys (70)</button>
    <button class="tab" data-tab="modes">2. Modes &amp; Top-10 Models</button>
    <button class="tab" data-tab="installer">3. 1-Click Installer &amp; Status</button>
  </div>

  <section id="sec-providers" class="section active">
    <div class="controls">
      <select id="providerSelect" style="min-width:250px"><option value="">-- Quick Select Provider --</option></select>
      <input id="searchBox" class="search" type="text" placeholder="Search 70 providers (OpenAI, Anthropic, OpenRouter, Groq, Hugging Face, Ollama...)">
    </div>
    <div id="catBar" class="cats"></div>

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
      <div class="icard">
        <h3>Claude Code UI Plugin</h3>
        <p style="font-size:13px;color:var(--muted)">Installs the dark Claude Code UI, centered prompt bar, silent dropdown, and Gemini 4 Hydrogen effort switcher into BetterGravity.</p>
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
          <button class="btn" onclick="switchMode('base')">Hydrogen 4</button>
        </div>
      </div>
    </div>
    <div id="instMsg" class="status-msg" style="margin-top:14px"></div>
  </section>
</div>

<script>
let STATE = null;
let ACTIVE_CAT = "All";
let SELECTED_PID = null;
let ACTIVE_MODE = "intelligence";

async function api(path, opts) {
  const res = await fetch(path, opts);
  return await res.json();
}

async function loadState() {
  STATE = await api("/api/state");
  renderHeader();
  renderCategories();
  renderProviderDropdown();
  renderProviders();
  renderModeTabs();
  renderModePanel();
  renderInstaller();
}

function renderHeader() {
  const saved = Object.keys(STATE.saved_providers || {}).length;
  document.getElementById("savedCount").textContent = saved + " Configured";
  const s = STATE.system || {};
  const m = (s.active_mode && s.active_mode.label) ? s.active_mode.label : "Unknown";
  document.getElementById("sysPills").innerHTML =
    `<span class="pill ${s.bridge_active ? 'ok' : ''}">Bridge: ${s.bridge_active ? 'Active' : 'Stopped'}</span>` +
    `<span class="pill ${s.plugin_installed ? 'ok' : ''}">Claude UI Plugin: ${s.plugin_installed ? 'Installed' : 'Not Installed'}</span>` +
    `<span class="pill accent">Active Mode: ${m}</span>`;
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
  const sel = STATE.mode_models[ACTIVE_MODE] || {primary: "native/gemini-4-hydrogen", active_10: [], standby: [], critics: []};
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
        <strong>No LLM API keys added yet.</strong> Using native <code>Gemini 4 Hydrogen</code>. Paste any LLM provider key in <strong>Tab 1</strong> and this mode will auto-select only models you actually have.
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
      <td>${c.role || "Discovered from your API key"}</td>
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

function renderInstaller() {
  const s = STATE.system || {};
  document.getElementById("stPlugin").innerHTML = s.plugin_installed
    ? '<span class="badge ok">Installed in ~/.config/BetterGravity/plugins</span>'
    : '<span class="badge">Not installed yet</span>';
  document.getElementById("stBridge").innerHTML = s.bridge_active
    ? '<span class="badge ok">Running (systemd --user active)</span>'
    : '<span class="badge">Stopped</span>';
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

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._send(200, HTML_PAGE.encode("utf-8"), "text/html; charset=utf-8")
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
                "providers": PROVIDERS,
                "saved_providers": safe_saved,
                "mode_meta": MODE_META,
                "mode_top10": MODE_TOP10,
                "mode_models": read_mode_models(),
                "owned_models": build_owned_models(raw_store),
                "system": system_status(),
            })
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._read_body()

        if path == "/api/provider/save":
            pid = str(body.get("id", "")).strip()
            meta = PROVIDER_MAP.get(pid)
            if not meta:
                return self._json(400, {"ok": False, "message": "Unknown provider"})
            store = read_providers_store(include_env=False)
            prev = store.get(pid) or {}
            new_key = str(body.get("api_key", "")).strip() or str(prev.get("api_key", "")).strip()
            base_url = str(body.get("base_url", "")).strip() or meta["base"]
            if not new_key and meta["style"] != "local":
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
            for pid, entry in store.items():
                if pid not in MEDIA_ONLY_PROVIDERS and isinstance(entry, dict) and entry.get("api_key") and not entry.get("models"):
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
                "message": f"Auto-picked strictly from your {n_owned} available API-key model(s) (including Env Locked keys) and synced GEMINI.md." if n_owned else "No LLM API keys detected yet — set all modes to native Gemini 4 Hydrogen.",
            })

        if path == "/api/modes/save":
            cur = read_mode_models()
            for mode in MODE_TOP10:
                if mode in body and isinstance(body[mode], dict):
                    cur[mode] = {
                        "primary": str(body[mode].get("primary", cur[mode]["primary"])),
                        "critics": [str(x) for x in (body[mode].get("critics") or [])][:5],
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
            write_mode_models(cur)
            return self._json(200, {"ok": True, "message": "Saved Top-10 mode model routing and synced GEMINI.md."})

        if path == "/api/action":
            act = str(body.get("action", ""))
            if act == "install_plugin":
                script = REPO_DIR / "scripts" / "install-claude-code-plugin.sh"
                if not script.is_file():
                    return self._json(404, {"ok": False, "message": "Plugin installer script not found."})
                r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=20)
                return self._json(200, {"ok": r.returncode == 0, "message": (r.stdout or r.stderr).strip()})
            if act == "restart_bridge":
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
                subprocess.run(["systemctl", "--user", "reset-failed", "titan-mode-bridge.service"], check=False)
                r = subprocess.run(["systemctl", "--user", "enable", "--now", "titan-mode-bridge.service"], capture_output=True, text=True)
                subprocess.run(["systemctl", "--user", "restart", "titan-mode-bridge.service"], check=False)
                notify_bridge_sync()
                return self._json(200, {"ok": r.returncode == 0, "message": "Bridge restarted and synced."})
            if act == "switch_mode":
                mode = str(body.get("mode", "titan-max"))
                try:
                    req = urllib.request.Request(BRIDGE_URL, data=json.dumps({"mode": mode}).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
                    urllib.request.urlopen(req, timeout=3).read()
                    return self._json(200, {"ok": True, "message": f"Switched active mode to {mode} and updated GEMINI.md."})
                except Exception as exc:
                    return self._json(500, {"ok": False, "message": f"Bridge unreachable: {exc}"})
            return self._json(400, {"ok": False, "message": "Unknown action"})

        return self._json(404, {"error": "not found"})

    def log_message(self, *args):
        return


if __name__ == "__main__":
    print(f"[orion-gui] Listening on http://{HOST}:{PORT}", flush=True)
    ReusableServer((HOST, PORT), StudioHandler).serve_forever()
