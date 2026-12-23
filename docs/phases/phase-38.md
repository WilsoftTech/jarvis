# Phase 38 · Desktop model choice

**Implementation · 100% complete** in the development build.

Select **Local → Use local Qwen** for the pinned Ollama model. For hosted models choose **API**, select the provider, enter its model ID and save the matching API key. The first launch after upgrading also shows this choice. Settings lets you switch the active model, replace a key or confirm its removal. Removing the active key returns to local mode. Local removal does not revoke a key at its provider.

Supported providers are OpenRouter, OpenAI, Anthropic, Google Gemini, DeepSeek, xAI, Mistral and Groq. OpenRouter accepts IDs such as `openrouter/free` or `vendor/model`. Suggested IDs are editable. Check your account's model access, pricing and data policy before sending. Saving a credential does not verify account access.

Mute hands-free to use the editor. Choose **Review**, inspect the question, provider and model, then click **Send once** within 30 seconds. Changing Settings cannot redirect an existing review. Deny it and propose again to use another destination. Use local Qwen or voice for screen questions. Clock commands stay local.

## Verification

Offline tests use synthetic keys and mock HTTP transports. They cover each provider, response decoding, rejected destinations, missing keys, HTTP failures, redirects, screen refusal and emergency stop. A separate Windows check created, replaced, read and removed a unique dummy credential. Edge exercises first launch and Settings with a stub host. Live provider access, billing, packaging and independent review remain untested.
