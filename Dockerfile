FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS base
WORKDIR /app
COPY api.lock .
RUN pip install --no-cache-dir -r api.lock awslambdaric==3.1.1
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp HF_HOME=/tmp/hf
FROM base AS api
COPY src/*.py /app/
COPY web/ /app/web/
COPY config/HuggingFaceTB.json config/Qwen.json config/prices.json config/catalog.json /app/config/
ENTRYPOINT ["python","-m","awslambdaric"]
CMD ["app.handler"]
FROM base AS compiler
RUN apt-get update && apt-get install -y --no-install-recommends g++ cmake make git
COPY native native
RUN cmake -S native -B build -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF -DBUILD_SHARED_LIBS=OFF -DGGML_OPENMP=OFF -DCMAKE_BUILD_TYPE=Release && cmake --build build --target llama-quantize llama-server -j 3
FROM base AS worker
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.7.0 && pip install --no-cache-dir -r requirements.txt
COPY --from=compiler /app/build/bin/llama-server /app/build/bin/llama-quantize bin/
COPY native/gguf-py native/gguf-py
COPY native/convert_hf_to_gguf.py native/
COPY src/*.py /app/
COPY web/ /app/web/
COPY config/HuggingFaceTB.json config/Qwen.json config/prices.json config/catalog.json /app/config/
COPY Apache.txt /app/
ENTRYPOINT ["python","-m","awslambdaric"]
CMD ["worker.handler"]

