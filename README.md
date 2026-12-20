# QuantForge | Winter Hacks

> Where can I leave blankets on Saturday?

A volunteer at our sample winter drive needs one answer, **North Hall**. QuantForge checks whether a smaller model still gets that right before you put it to work.

Describe the task and your device in builder chat. QuantForge searches Hugging Face. Gemini suggests models and tests. Edit the expected answers, compare compression levels, then download the GGUF or chat with a passing model on AWS Lambda.

## Three questions from the winter drive

We ran the same prompts on a local CPU with llama.cpp b5401. Each check looks for a required phrase and rejects a conflicting one.

| Model | F16 size | Q4_K_M size | Checks passed before and after |
| --- | ---: | ---: | ---: |
| Qwen2.5 0.5B Instruct | 994 MB | 398 MB | 3/3 → 3/3 |
| SmolLM2 135M Instruct | 271 MB | 105 MB | 0/3 → 0/3 |
| SmolLM2 360M Instruct | 726 MB | 271 MB | 1/3 → 1/3 |
| Qwen2.5 Coder 0.5B Instruct | 994 MB | 398 MB | 3/3 → 1/3 |

[Read the answers and timings](winter-results.json). These scores apply only to the [three benchmark questions](winter_benchmark.py).

## Run locally

On Windows, install Git, uv and curl. Run `.\start.ps1` in PowerShell and open [localhost:8777](http://127.0.0.1:8777). Allow at least 6 GB of free disk space. Use **Search models** to pick a model manually, or [configure a planner](API.md) before starting the server.

[Winter demo](DEMO.md) · [AWS setup and cleanup](CLOUD.md) · [Model revisions](catalog.json) · [llama.cpp](https://github.com/ggml-org/llama.cpp/tree/bc098c3cf0aac93e57e9bda9d95e2456acf88894)
