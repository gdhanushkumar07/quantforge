# Winter drive desk

A volunteer can take an older laptop to a collection point with unreliable Wi-Fi. The aim is to shrink a model without sending donors to the wrong place.

1. Select Gemini in builder chat and choose **Build a winter drive assistant**. Review the sample locations and opening hours under Settings.
2. Open **Quality tests**. The blanket question requires "North Hall" and rejects "East Gate". Edit the facts and checks together if the location changes.
3. Compare two compression levels. Review the model license, decide whether to include a hosted preview and approve the plan.
4. Inspect both sets of answers, the file sizes and the decode speeds. Save the measurements as JSON. If the compressed version loses an answer, try higher precision. If both versions fail, review the reference or try another model.
5. Download the GGUF and offline kit. Extract the ZIP beside the GGUF. With Python 3.12 and llama-server b5401 on your PATH, run `python offline.py`. The helper verifies the model checksum before opening a local chat.
6. For an AWS preview, open **My models** and ask the same blanket question. Stop hosting when done and follow the [cleanup steps](CLOUD.md).

Only use synthetic facts for a public recording. Keep sign-in details, personal data and download links out of frame.
