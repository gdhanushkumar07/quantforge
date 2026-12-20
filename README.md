# QuantForge | Winter Hacks

Can a smaller model still answer your questions? Describe a task in chat. Gemini asks for missing details and suggests checks. QuantForge searches Hugging Face for compatible text models.

1. Choose a model and review the expected answers in chat.
2. Approve the license and build. The AWS worker downloads the selected revision, converts it to F16 and quantizes it.
3. Compare answers, file sizes and speed. Download the GGUF and companion kit, or chat with a passing model during a short AWS preview.

Scores count phrase matches on your examples. They don't measure general accuracy. The demo supports small Apache-2.0 Llama and Qwen2 instruction models. AWS usage can consume credits.

[Try the winter demo](DEMO.md) | [Configure Gemini](API.md) | [AWS setup and cleanup](CLOUD.md)

For local use on Windows, install Git, uv and curl, configure Gemini in PowerShell, then run .\start.ps1 and open [localhost:8777](http://127.0.0.1:8777). Allow at least 6 GB of free disk space.
