#!/usr/bin/env bash
# One-time setup: create a Python virtual env and install the aligner.
# Re-run any time to repair the environment.
set -e
cd "$(dirname "$0")"

echo "Creating virtual environment in .venv ..."
python3 -m venv .venv

echo "Installing PyTorch + torchaudio (CPU builds) ..."
.venv/bin/pip install --upgrade pip wheel -q
# Both must come from the CPU index, or torchaudio grabs a CUDA build that
# fails to load (libcudart.so).
.venv/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu -q

echo "Installing stable-ts (alignment) + demucs (vocal separation) ..."
.venv/bin/pip install stable-ts demucs -q
# Re-pin CPU torch/torchaudio in case a dep nudged them to a CUDA build.
.venv/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu -q

echo
echo "Done. Activate it with:   source .venv/bin/activate"
.venv/bin/python -c "import stable_whisper, torch; print('OK — torch', torch.__version__)"
