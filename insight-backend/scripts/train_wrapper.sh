#!/bin/bash
set -e

# Check for model existence
model_file="/app/models/lstm_ae.pt"
force=${TRAIN_FORCE:-false}

if [ -f "$model_file" ] && [ "$force" != "true" ]; then
    echo "Model exists at $model_file. Skipping training."
    echo "Set TRAIN_FORCE=true to force retraining."
    exit 0
fi

echo "Starting training..."
# Pass all arguments to the training script
python -m training.train "$@"
