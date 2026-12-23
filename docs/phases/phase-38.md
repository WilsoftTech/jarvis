# Phase 38 · Desktop model choice

**Implementation · 100% complete** in the development build.

Select **Local → Use local Qwen** for the pinned Ollama model. For hosted models choose **API**, paste a key into the masked field and wait for the provider check. For a shared or unfamiliar key format, select the intended provider and press **Check with…**. After green confirmation, choose a listed model and save. The first launch after upgrading also shows this choice. Settings lets you switch the active model, replace a key or confirm its removal. Removing the active key returns to local mode. Local removal does not revoke a key at its provider.

Supported providers are OpenRouter, OpenAI, Anthropic, Google Gemini, DeepSeek, xAI, Mistral and Groq. Jarvis suggests the current model, the provider default or the first text candidate in the returned catalog. A key can authorize multiple models. A check makes no generation request. Saved credentials can be checked again from Settings. Confirm pricing and data policy before sending.

A rejected or disabled key cannot replace a saved key. Permission failures, budget limits, rate limits and connectivity failures block saving. Try again after resolving the issue. Catalog access is a prerequisite. Some restricted keys can generate text but cannot list models. A green check cannot establish paid generation access or future quota. See [ADR 045](../decisions/ADR-045.md).

Mute hands-free to use the editor. Choose **Review**, inspect the question, provider and model, then click **Send once** within 30 seconds. Changing Settings cannot redirect an existing review. Deny it and propose again to use another destination. Use local Qwen or voice for screen questions. Clock commands stay local.

## Spoken questions

Choosing a hosted model also sends spoken questions to it, without review. To keep speech on this PC, clear **Answer spoken questions with…** under Voice in Settings. If you chose a model before this change, tick that box once or choose the model again. A hands-free session restarts when the model changes. The label beside the status names the model answering. Screen questions and app tasks always use local Qwen. See [ADR 047](../decisions/ADR-047.md).

## Verification

Offline tests use synthetic keys and mock HTTP transports. They cover each provider, response decoding, rejected destinations, missing keys, HTTP failures, redirects, screen refusal and emergency stop. A separate Windows check created, replaced, read and removed a unique dummy credential. Edge exercises first launch and Settings with a stub host. Follow-up tests cover all eight metadata adapters, failed and expired keys, mismatched destinations, no write on failure, ambiguous pastes and stale responses. The Edge checks exercise the green state at 380 × 540 and 442 × 640. Live provider access, billing, packaging and independent review remain untested.

The voice follow-up added offline tests for each provider's instructions and earlier turns, route validation, bounded memory, loading without text and failure without fallback. Edge checks cover switching to a hosted model and back during hands-free at both panel sizes, and no restart after an emergency stop. A scripted conversation with the real local model gave the correct date, understood a follow-up and refused to set an alarm. Physical speech and live hosted voice answers remain untested.
