#!/bin/bash
set -e

# Output file path (must match internal container path)
outfile="/app/data/hist_with_anoms.csv"

# Force regeneration flag
force=${HIST_FORCE_REGEN:-false}

if [ -f "$outfile" ] && [ "$force" != "true" ]; then
    echo "Historical data exists at $outfile. Skipping generation."
    echo "Set HIST_FORCE_REGEN=true to force regeneration."
    exit 0
fi

echo "Generating historical data to $outfile..."
python historical_generator.py --mode training --equip 3
